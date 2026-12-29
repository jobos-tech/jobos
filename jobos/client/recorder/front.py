"""The windows on the screen: which of them can be seen, which are left out of the recording, and
what a person is told about that.

Whoever has the pictures in hand asks the system for the windows of the moment, which is a look,
and judges each picture by it: the feeder of the screen on Windows and on X11, and the helper
application on a Mac. The rules are here, and `tests/front_cases.json` holds their answers for the
helper, which is not written in Python. Each system's own module has the look.
"""

from __future__ import annotations

from dataclasses import dataclass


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
