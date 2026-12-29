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

    list.json   what is left out, for this system alone and in small letters: {"apps": [names of
                applications], "titles": [words of titles], "keep_titles": whether the log keeps
                titles}. The recorder and the command that changes the list write it, and every
                judge reads it.
    now.json    what a judge knows at this moment. `jobos client status` reads it, and so does the
                judge of the next feeder. It names applications that are left out, so it stays on
                this computer.
"""

from __future__ import annotations

import threading
import time
from dataclasses import dataclass
from pathlib import Path

from jobos import files
from jobos.client import front_log
from jobos.client.recorder import shared


@dataclass(frozen=True)
class Window:
    """A window in a look. A look has them from the one in front to the one farthest back, without
    those that are minimized or hidden."""

    app: str
    """What the system calls the application: a bundle identifier, the name of a program's file, or
    the class of a window. It is compared without regard to case."""
    name: str
    """What a person calls it."""
    title: str
    """What stands in the title of the window, empty where the system does not tell it."""
    box: tuple[int, int, int, int]
    """Left, top, width and height, in pixels of the recording."""
    solid: bool
    """Whether nothing behind it shows through it. This is said only of a window of which it is
    known: a mistake here puts a password into the recording."""
    front: bool
    """Whether it takes what is typed."""


def seen(windows: list[Window], screen: tuple[int, int]) -> list[Window]:
    """Those of which some part lies on the recorded screen, `screen` wide and high, and is not
    covered by solid windows before it. `windows` come from front to back."""
    return [one for place, one in enumerate(windows) if _shows(one, windows[:place], screen)]


def left_out(windows: list[Window], screen: tuple[int, int], listed: dict) -> list[Window]:
    """Those that can be seen and that the list names: by the application, or by a word that is
    anywhere in the title. `listed` is what `front/list.json` holds, in small letters.

    The list is asked first. As a rule no window is on it, and this then costs next to nothing with
    each picture."""
    return [one for place, one in enumerate(windows)
            if _is_listed(one, listed) and _shows(one, windows[:place], screen)]


def _is_listed(window: Window, listed: dict) -> bool:
    title = window.title.lower()
    return window.app.lower() in listed["apps"] or any(word in title for word in listed["titles"])


def _shows(window: Window, before: list[Window], screen: tuple[int, int]) -> bool:
    """Whether a pixel of `window` is on the screen and under none of the solid windows `before`.
    What is open of it is kept as rectangles, from which each of those takes its own away."""
    left, top, width, height = window.box
    rest = (max(left, 0), max(top, 0), min(left + width, screen[0]), min(top + height, screen[1]))
    still_open = [rest] if rest[0] < rest[2] and rest[1] < rest[3] else []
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


def plain(width: int, height: int) -> bytes:
    """The picture that stands in the place of those that are left out: one dark gray, as the
    feeders deliver a picture (NV12 in the range from 16 to 235), with nothing written on it. The
    words of the screen are read from the pictures, and every search for a word on this one would
    find it."""
    return b"\x30" * (width * height) + b"\x80" * (width * height // 2)


LOOK_SECONDS = 0.1
"""How often the windows are looked at, whatever the feeder waits for meanwhile."""

LIST_SECONDS = 1.0
"""How often `list.json` is read, and so the longest time until a change of the list counts."""

SAY_SECONDS = 10.0
"""How often `now.json` is written although nothing in it has changed, and how long the windows
cannot be told before it says so."""

OLD_SECONDS = 30.0
"""The age from which on `now.json` says nothing about the present."""


NOTHING = {"apps": frozenset(), "titles": ()}
"""What a judge has of an empty `list.json`."""


class Judge:
    """Whether a picture of the screen may be written.

    One rule decides it: a picture is written if the look that was made after it had arrived sees
    no window of the list, and if it was taken at least `gone_seconds` after the last look that did.
    The first half is for a window that comes. The second is for one that goes: on a busy computer a
    picture arrives more than a second after it was taken, so when it arrives says nothing about
    what it shows.

    A look is made with each picture and, by a thread of the judge, ten times a second besides. The
    feeder can be waiting for a program or for the encoder while a window comes and goes, and that
    window is in the picture that arrives next. A second thread has the files, so that no look waits
    for the disk.

    **What cannot be told counts as something to leave out.** That is a look that fails, and a list
    that could not be read since this judge began. A person who has put a password manager on the
    list must not find it in the film because something else went wrong. With an empty list nothing
    is left out, whatever fails.

    **The log says no more than the film shows** (`note`). While that is plain, it says that
    something was left out and names no window, and of a time in which nobody could tell the windows
    it says nothing.
    """

    def __init__(self, look, screen: tuple[int, int], directory: Path, clock=time.monotonic, *,
                 gone_seconds: float):
        """`look()` gives the windows that are on the screen, from front to back, as a list of
        `Window`. No two threads are in it at once. `screen` is the width and the height of what is
        recorded, and `directory` the one that is called `front`. `clock` is the one by which
        `allows` is told when a picture was taken.

        `gone_seconds` is how long a picture can still show a window after the last look that had
        it. A system draws a window for a while after it has taken it off its list, as while it
        fades out. How long differs from system to system, and the film stays plain for that time,
        so the module that has the look says it."""
        self.look, self.screen, self.directory = look, screen, Path(directory)
        self.clock, self.gone_seconds = clock, gone_seconds
        self.lock = threading.Lock()        # around a look and what it leaves in this object
        self.log = front_log.Log(self.directory)
        self.keep_titles = False            # until a list says so
        self.listed: dict | None = None     # None until a list could be read
        self.seen_at = float("-inf")        # when a look saw a window of the list last
        self.plain = False                  # from then on until a picture may be written again
        self.unsure = False                 # whether that is because nobody could tell the windows
        self.names: list[str] = []          # the applications that the last look saw
        self.since: float | None = None     # when that began, None while nothing is left out
        self.failing: float | None = None   # since when the windows cannot be told
        self.error = ""                     # and why
        self.front: dict | None = None      # the application in front, and when it was last
        self.front_at = float("-inf")
        self.changed, self.ended = threading.Event(), threading.Event()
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
        allowed = taken >= self.seen_at + self.gone_seconds
        if allowed:
            self.plain = False
        return allowed

    def gone(self) -> bool:
        """Whether no window of the list has been seen for `gone_seconds`. If a picture is still
        not allowed then, it is time to start the program that grabs the screen anew."""
        return self.clock() >= self.seen_at + self.gone_seconds

    def wait(self) -> float:
        """How long the feeder may wait for a new picture: as long as ever, or a tenth of a second
        while something is left out, so that the film comes back in time."""
        return shared.REPEAT_SECONDS if self.gone() else LOOK_SECONDS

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
            try:
                windows = self.look()
                names = list(dict.fromkeys(one.name or one.app for one in left_out(
                    windows, self.screen, self.listed or NOTHING)))
                front = next(({"app": one.app, "name": one.name} for one in windows if one.front),
                             None)
            except Exception as failed:         # whatever it is, the windows cannot be told
                error = getattr(failed, "strerror", None) or str(failed) or type(failed).__name__
            if self.listed is None:
                error = f"the list {self.directory / 'list.json'} cannot be read"
            elif self.listed == NOTHING:
                error = ""
            now, before = self.clock(), (self.names, self.front, self.error)
            if names or error:
                self.seen_at, self.plain, self.unsure = now, True, not names
            self.since = None if not names else now if self.since is None else self.since
            self.failing = None if not error else now if self.failing is None else self.failing
            self.names, self.error = names, error
            if front:
                self.front, self.front_at = front, now
            elif now - self.front_at > front_log.FRONT_SECONDS:
                self.front = None
            if self.note(windows, now) or (self.names, self.front, self.error) != before:
                self.changed.set()

    def note(self, windows: list[Window] | None, now: float) -> bool:
        """Hand the window in front to the log. `windows` are those of the look that was made at
        the moment `now`, None where it failed. Returns whether the log has something to write."""
        plain = self.plain or now < self.seen_at + self.gone_seconds
        if windows is None or plain and self.unsure:
            self.log.lost()
            return False
        ahead = next((one for one in windows if one.front), None)
        # One of the list can be in front and in no picture, and then the film goes on. A window
        # with two names is there once for each, and one of the two alone says that it is in front.
        if plain or ahead and any(_is_listed(one, self.listed) for one in windows if
                                  (one.name, one.title, one.box)
                                  == (ahead.name, ahead.title, ahead.box)):
            return self.log.look(time.time(), front_log.LEFT_OUT)
        return self.log.look(time.time(), ahead and (
            ahead.app, ahead.name, ahead.title if self.keep_titles else None))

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
        except (OSError, LookupError, TypeError, AttributeError):
            return
        self.listed = {"apps": frozenset(apps), "titles": tuple(filter(None, titles))}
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
        """Take up when a window of the list was last seen from the feeder before this one.

        That feeder may have ended while one was there. Then nobody has seen it go, and it counts as
        seen for as long as the file counts."""
        left = shared.read(self.directory / "now.json")
        try:
            last = left["seen"]
            if left["left_out"] or left["error"]:
                last = left["at"] + OLD_SECONDS
            # A clock that was set back since makes it a moment that is still to come.
            self.seen_at = self.clock() - max(0.0, time.time() - last)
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

PROMISED = ("cut", "plain")
"""The answers of a capture module by which something is left out."""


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
        return [PROMISE["picture"], PROMISE["sound_mac" if how == "cut" else "sound"],
                PROMISE["window"]]
    return [NOT_YET if tells else NO_WINDOWS]


def named(names: list[str]) -> str:
    """Names as a sentence has them: A, B and C."""
    return " and ".join(filter(None, [", ".join(names[:-1]), names[-1]]))


def cannot_tell(reason: str) -> str:
    """What a person is told while nobody can tell which windows are open. A plain picture stands in
    the place of every one then, because a password manager can be among those windows."""
    return (f"JobOS cannot tell which windows are open ({reason}), so no picture is recorded. The "
            "sound goes on. `jobos client leave-out` says what is left out.")
