"""The look at the windows of an X display (`jobos.client.recorder.front` says what a look is for),
how large that display is, how its pixels lie, and which part of it each screen shows.

The window manager keeps a list of the windows that it manages, from back to front. The X server
says of each what it is, where it is, and whether something behind it shows through. Nobody has to
grant that. A display without a window manager, as one can be that shows a single program, has no
such list, and the X server's own tree of windows takes its place. The shells of GNOME and Cinnamon
are asked on the session bus as well, because the X server does not know of their views.

`libxcb` opens the connection, because it knows where a display is and how it lets a program in. It
is there wherever a program for X runs, and ffmpeg reads the display through it. The questions are
written and read here in the form that the X protocol gives them, many at a time: a look has more
than a hundred, and is made up to twenty times a second. A question that the server refuses, such as
one about a window that has just gone, is a missing answer and no more.

The library is loaded only once a display is opened, so the module imports on every system.
"""

from __future__ import annotations

import ctypes
import functools
import itertools
import os
import re
import socket
import struct
import sys
import threading
import time
from ctypes import POINTER, Structure, byref, c_char_p, c_int, c_uint32, c_void_p
from dataclasses import dataclass, replace
from pathlib import Path
from urllib.parse import unquote

from jobos.client.recorder import front

LIBRARY = "libxcb.so.1"

NAMES = ("_NET_ACTIVE_WINDOW", "_NET_CLIENT_LIST_STACKING", "_NET_CURRENT_DESKTOP",
         "_NET_FRAME_EXTENTS", "_NET_SUPPORTING_WM_CHECK", "_NET_WM_DESKTOP", "_NET_WM_NAME",
         "_NET_WM_OPAQUE_REGION", "_NET_WM_STATE", "_NET_WM_STATE_HIDDEN", "_NET_WM_STATE_SHADED",
         "_NET_WM_WINDOW_OPACITY", "_NET_WM_WINDOW_TYPE", "_NET_WM_WINDOW_TYPE_DESKTOP",
         "_NET_WM_WINDOW_TYPE_DOCK")
"""What a window manager and the programs say of windows, by the names of the desktops' common
specification (EWMH). The X server gives each name a number."""

WM_CLASS = 67
"""The number of the property that says which application a window is of. It is the same on every X
server."""

SNAPS = Path("/var/lib/snapd/desktop/applications")
"""Where Snap keeps the files from which a desktop makes its menu."""

ABOUT = (WM_CLASS, "_NET_FRAME_EXTENTS", "_NET_WM_DESKTOP", "_NET_WM_NAME",
         "_NET_WM_OPAQUE_REGION", "_NET_WM_STATE", "_NET_WM_WINDOW_OPACITY", "_NET_WM_WINDOW_TYPE")
"""What every window is asked for."""

PIECES = 64
"""How many rectangles of a window's shape are looked at. A window with more of them, as one that is
cut to letters, hides less by this than it does."""

EVERYWHERE = 0xFFFFFFFF
"""The number of the desktop for a window that is on all of them."""

PREVIEWS = frozenset({"kwin", "marco", "xfwm4"})
"""The classes of windows, in small letters, in which a desktop shows the others in small, as KDE,
MATE and Xfce do for Alt+Tab. Such a window is no part of the window manager's list. GNOME and
Cinnamon draw theirs without a window, and X11 tells nothing of it."""

SHELLS = {"gnome shell": ("org.gnome.Shell", "/org/gnome/Shell", ("OverviewActive",)),
          "muffin": ("org.Cinnamon", "/org/Cinnamon", ("OverviewActive", "ExpoActive"))}
"""The shells of GNOME and Cinnamon by a word in the name of their window manager: what each is
called on the session bus, and the properties that say that its view of all windows is open, or of
all desktops."""

ANSWER_SECONDS = 0.25
"""How long a shell gets for an answer. The longest took 0.12 seconds, while the view opened beside
eight programs that never wait."""

YES, NO = (b"\x01b\0\0" + struct.pack("=I", truth) for truth in (1, 0))
"""What the session bus returns for a property that is true, and for one that is not."""

LOCKERS = {"light-locker": (), "xfce4-screensaver": ("/lock/enabled",
                                                     "/lock/saver-activation/enabled")}
"""The programs that lock the screen on Xfce, by the class of their windows in small letters. Each
covers every screen with such a window. That of light-locker comes with a lock alone. That of
xfce4-screensaver comes with its screen saver too, and nothing on the display tells the one from
the other. So its settings do, which are named here: the first has it lock at all, and the second
has the saver lock. Both are on until somebody switches them off."""

GONE_SECONDS = 0.5
"""How long a picture can still show a window after the first look that does not have it any more
(`front.Judge`). What decides it is the program that puts the windows together on the display. Many
let a window that has gone fade out, and it is on no list by then.

On a virtual computer with four processors and no graphics chip, a window of one color was hidden,
closed, minimized, sent to another desktop and ended with its program, once at rest and once beside
eight programs that never wait. A trace of it stayed for 0.37 seconds at the most with picom and the
fading of its own example, for 0.29 on KDE, 0.26 on GNOME, 0.23 on Cinnamon, and for 0.02 with the
program that Xfce brings. This is a third more than the longest. A person who has set a slower
fading than these can have the end of it on the film."""

ONE_AT_A_TIME = "mutter", "gnome shell", "kwin"
"""Words in the names of the window managers that show one desktop on all screens and leave the
windows of the others where they are, so that the X server takes them for shown. Most take those
windows away. And some show two desktops at once, each on a screen of its own: a window that is not
on the present one can be in the picture there."""


def there() -> bool:
    """Whether this computer has the library, without which there is no `Display`."""
    try:
        return bool(ctypes.CDLL(LIBRARY))
    except OSError:
        return False


class Screens(Structure):
    """xcb_screen_iterator_t. A screen begins with the number of its root window."""

    _fields_ = [("root", POINTER(c_uint32)), ("rest", c_int), ("index", c_int)]


class Display:
    """A connection to the X server that `DISPLAY` names. Several threads may use it."""

    def __init__(self):
        """Raises OSError where `libxcb` is not there or the X server does not answer."""
        self.xcb, self.lock = ctypes.CDLL(LIBRARY), threading.Lock()
        number = c_int()
        self.connection = self.library("xcb_connect", c_void_p, (c_char_p, None),
                                       (c_void_p, byref(number)))
        ours = (c_void_p, self.connection)
        if self.library("xcb_connection_has_error", c_int, ours):
            self.library("xcb_disconnect", None, ours)
            raise OSError(f"the X display {os.environ.get('DISPLAY', '')} does not answer")
        setup = self.library("xcb_get_setup", c_void_p, ours)
        screens = self.library("xcb_setup_roots_iterator", Screens, (c_void_p, setup))
        for _ in range(number.value):
            self.library("xcb_screen_next", None, (c_void_p, byref(screens)))
        self.root = screens.root[0]
        self.bgr0 = self._has_bgr0(setup, ctypes.string_at(screens.root, 40)[38])
        self.socket = socket.socket(
            fileno=os.dup(self.library("xcb_get_file_descriptor", c_int, ours)))
        self.socket.setblocking(True)
        self.atoms = {name: struct.unpack_from("=I", said, 8)[0]
                      for name, said in zip(NAMES, self.ask([number_of(name) for name in NAMES]))}
        # The number of the requests about shapes. It is 0 on a server that has none, and then the
        # server refuses the question what shape a window has.
        self.shapes = self.ask([number_of("SHAPE", 98)])[0][9]
        self.shell, self.settings = Shell(), Settings()
        self.known: dict[int, float] = {}   # since when a look knows each window, shown or not
        self.counter: bytes | None = None   # the question of `idle`, None until it is known
        self.hears = False          # whether the server says which windows come up
        self.came: set[int] = set()         # those that no window manager frames, since a look

    def _has_bgr0(self, setup, depth) -> bool:
        """Whether the pixels of a display with colors of `depth` bits are what ffmpeg calls `bgr0`:
        blue, green, red and a byte that nobody uses. It is so nearly everywhere. A remote desktop
        can have 16 bits, though, and a server on another kind of processor the other order. ffmpeg
        decides it by the same three things, which the server says of itself (`setup`)."""
        known = (c_void_p, setup)
        forms = ctypes.string_at(
            self.library("xcb_setup_pixmap_formats", c_void_p, known),
            8 * self.library("xcb_setup_pixmap_formats_length", c_int, known))
        bits = {forms[at]: forms[at + 1] for at in range(0, len(forms), 8)}
        lowest_first = ctypes.string_at(setup, 40)[30] == 0
        return depth in (24, 32) and bits.get(depth) == 32 and lowest_first

    def library(self, name, result, *arguments):
        """Call a function of `libxcb`. Each argument is given with its kind."""
        function = getattr(self.xcb, name)
        function.restype, function.argtypes = result, [kind for kind, _ in arguments]
        return function(*(value for _, value in arguments))

    def close(self) -> None:
        self.shell.close()
        self.settings.close()
        self.socket.close()
        self.library("xcb_disconnect", None, (c_void_p, self.connection))

    def ask(self, questions: list[bytes], order: bytes = b"") -> list[bytes | None]:
        """The server's answers to `questions`. They are sent together, so all of them cost one way
        to the server and back. `order` goes before them: a request that has no answer.

        An answer is as the protocol has it. It is None where the server refused the question.
        Raises OSError once the server is gone."""
        answers, said, at = [], b"", 0
        with self.lock:
            self.socket.sendall(order + b"".join(questions))
            while len(answers) < len(questions):
                size = 32
                if len(said) >= at + 32 and said[at] == 1:
                    size += 4 * struct.unpack_from("=I", said, at + 4)[0]
                if len(said) < at + size:
                    # Each of the answers behind this one has 32 bytes at the least. The server
                    # sends them in many pieces, and to wait for all of that at once is one wait.
                    sure = size + 32 * (len(questions) - len(answers) - 1)
                    more = self.socket.recv(at + sure - len(said), socket.MSG_WAITALL)
                    if len(more) < at + sure - len(said):
                        raise OSError("the X server has gone")
                    said, at = said[at:] + more, 0
                    continue
                # 1 is an answer and 0 an error. Anything else is an event. The server sends it
                # behind what it answered before that and in front of what it answers afterward.
                if said[at] < 2:
                    answers.append(said[at:at + size] if said[at] else None)
                elif said[at] == 19 and said[at + 12]:
                    # MapNotify, of a window that says that no window manager is to frame it. Every
                    # other event is passed over, as the word that somebody changed the keyboard.
                    self.came.add(struct.unpack_from("=I", said, at + 8)[0])
                at += size
        return answers

    def held(self, window, name) -> bytes:
        """The question what `window` holds under a name of `NAMES` or a number: 4 KB of it, which
        is room for a thousand windows, and 32 KB of a title. What tells a private window stands at
        the end of the title, however long the one of the page is."""
        return question(20, window, self.atoms.get(name, name), 0, 0,
                        8192 if name == "_NET_WM_NAME" else 1024)

    def size(self) -> tuple[int, int]:
        """The width and the height of the display at this moment, in pixels."""
        return extent(self.ask([question(14, self.root)])[0])

    def monitors(self) -> list[tuple[front.Box, bool]]:
        """The part of the display that each screen shows, and whether that screen is the main one.
        Empty where the server does not tell it, as one from before 2015."""
        # The number of the requests about screens. It is 0 on a server that has none, which then
        # refuses the question: RRGetMonitors, for those alone that show something.
        number = self.ask([number_of("RANDR", 98)])[0][9]
        said = self.ask([question(number, self.root, 1, detail=42)])[0]
        found, at = [], 32
        for _ in range(struct.unpack_from("=I", said, 12)[0] if said else 0):
            main, outputs, *box = struct.unpack_from("=4xBxHhhHH", said, at)
            found.append((tuple(box), bool(main)))
            at += 24 + 4 * outputs
        return found

    def locked(self) -> bool:
        """Whether a program has the screen locked at this moment (`LOCKERS`). Its window is on the
        display as soon as the desktop is not to be seen any more. logind hears of the lock a second
        or two later, or never (`linux.session_and_idleness`). Raises OSError once the server is
        gone."""
        children = inside(self.ask([question(15, self.root)])[0])
        said = self.ask([one for child in children
                         for one in (question(3, child), self.held(child, WM_CLASS))])
        there = {words(kind)[1].lower() for one, kind in zip(said[::2], said[1::2])
                 if one and viewable(one)}
        return any(self.settings.are_on(names) for app, names in LOCKERS.items() if app in there)

    def idle(self) -> float | None:
        """For how many seconds nobody has touched a key or the mouse of this display, and None
        where the X server does not count that. Raises OSError once the server is gone.

        The server has it as a counter of its extension SYNC. It is asked over this connection, as
        everything else here, so no library for the extension has to be there. The extension for
        screen savers has the same number. The programs with which GNOME and KDE switch off a screen
        that nobody uses go by the counter, so it is there where they run."""
        if self.counter is None:
            self.counter = self._idle_counter()
        said = self.ask([self.counter])[0] if self.counter else None
        if said is None:
            return None
        high, low = struct.unpack_from("=iI", said, 8)
        return (high * 2 ** 32 + low) / 1000

    def _idle_counter(self) -> bytes:
        """The question for the counter of the thousandths of a second since the last touch, empty
        where the server has none."""
        # The number of the requests about counters. It is 0 on a server that has none, which then
        # refuses both questions. The first one says that version 3.1 is spoken here.
        number = self.ask([number_of("SYNC", 98)])[0][9]
        _, said = self.ask([question(number, *struct.unpack("=I", b"\3\1\0\0")),
                            question(number, detail=1)])
        at = 32
        for _ in range(struct.unpack_from("=I", said, 8)[0] if said else 0):
            counter, length = struct.unpack_from("=I8xH", said, at)
            if said[at + 14:at + 14 + length] == b"IDLETIME":
                return question(number, counter, detail=5)
            at += (14 + length + 3) // 4 * 4
        return b""

    def look(self) -> list[front.Window]:
        """The windows that are on the display at this moment, from front to back (`rows`). Raises
        OSError where the X server does not tell them."""
        return rows(self.windows())

    def windows(self) -> list[Shown]:
        """What is known of each window that is on the display, from front to back.

        While the desktop shows the windows in small (`in_small`), one that is minimized or covered
        can be seen in such a picture. Every window counts as shown on the whole display then, and
        none hides another. So it is once more where the desktop did that since the last look: a
        picture can have been taken meanwhile."""
        root = self.root
        # From the first look on the server says which windows come up on the display: the event
        # mask (0x800) of its root window, with SubstructureNotify (0x80000). Who asks for the size
        # alone does not hear of them, because the server would keep all that until the next
        # question.
        order = b"" if self.hears else question(2, root, 0x800, 0x80000)
        check, kept, active, desktop, place, tree = self.ask([
            self.held(root, "_NET_SUPPORTING_WM_CHECK"),
            self.held(root, "_NET_CLIENT_LIST_STACKING"), self.held(root, "_NET_ACTIVE_WINDOW"),
            self.held(root, "_NET_CURRENT_DESKTOP"), question(14, root), question(15, root)], order)
        self.hears = True
        with self.lock:
            came, self.came = self.came, set()
        manager, windows, children = numbers(check), numbers(kept), inside(tree)
        came.difference_update(manager)
        asked = [*children, *came.difference(children)]
        own, name, *said = self.ask([
            *(self.held(manager[0] if manager else root, one)
              for one in ("_NET_SUPPORTING_WM_CHECK", "_NET_WM_NAME")),
            *(question(3, child) for child in asked),
            *(question for window in windows for question in self.about(window))])
        own_ones = [(child, one) for child, one in zip(children, said) if one and one[26] == 2]
        popups = [(child, one) for child, one in zip(asked, said) if child in came
                  or one and one[26] == 2 and one[27] and child not in manager]
        said = said[len(asked):]
        if kept is None or content(kept) is None or not manager or numbers(own) != manager:
            # Nobody keeps the list at this moment. One that a window manager has left there when
            # it ended does not have the windows that came since.
            windows = self.of_applications([child for child, one in own_ones if viewable(one)])
            said = self.ask([question for window in windows for question in self.about(window)])
        name = text(name).lower()
        in_small = self.in_small(popups, came, name, extent(place))
        apart = any(one in name for one in ONE_AT_A_TIME)
        now = time.monotonic()
        self.known = {window: self.known.get(window, now) for window in windows}
        found, each = [], len(ABOUT) + 4
        for number in reversed(range(len(windows))):
            geometry, corner, attributes, shape, *properties = \
                said[number * each:(number + 1) * each]
            if not (geometry and corner and attributes):
                continue        # it went a moment ago
            holds = dict(zip(ABOUT, properties))
            state, on = numbers(holds["_NET_WM_STATE"]), numbers(holds["_NET_WM_DESKTOP"])
            here = on in ((), numbers(desktop), (EVERYWHERE,))
            if self.atoms["_NET_WM_STATE_SHADED"] in state:
                shown = here            # its title bar, and the window itself is taken away
            else:
                shown = viewable(attributes) and (here or not apart)
            if not in_small and (not shown or self.atoms["_NET_WM_STATE_HIDDEN"] in state):
                continue
            # The desktop itself and the panels. In MATE the desktop is a window of the file
            # manager, and nobody can close it.
            surface = bool({self.atoms["_NET_WM_WINDOW_TYPE_DESKTOP"],
                            self.atoms["_NET_WM_WINDOW_TYPE_DOCK"]}.intersection(
                                numbers(holds["_NET_WM_WINDOW_TYPE"])))
            first, second = ("", "") if surface else words(holds[WM_CLASS])
            title = "" if surface else text(holds["_NET_WM_NAME"])
            ahead = numbers(active)[:1] == (windows[number],) and not surface
            box, parts = covers(geometry, corner, shape, holds)
            if in_small:
                box, parts = (0, 0, *extent(place)), []
            new = now - self.known[windows[number]] < front.HOLD_SECONDS
            found.append(Shown(front.Window(second, name_of_a_snap(second) or second,
                                            title, box, False, ahead, new=new,
                                            number=windows[number]), first, parts))
        return found

    def in_small(self, popups, came, name, screen) -> bool:
        """Whether the desktop shows its windows in small, or did so since the last look. `popups`
        are the windows that no window manager frames, with their attributes: those that are on the
        display, and those that came up since then, whose numbers are `came`. `name` is that of the
        window manager.

        Such a view is in a window of its own (`PREVIEWS`), or KDE draws it over everything. Then
        an invisible window lies over the whole screen and takes the mouse. GNOME and Cinnamon draw
        theirs without any window, and their shell is asked (`SHELLS`).

        A window that came up and has gone cannot be asked what it was. Xfce ends the one of its
        switcher with each Alt+Tab. So it counts as such a view under a window manager that shows
        its views in a window."""
        said = self.ask([one for child, _ in popups
                         for one in (self.held(child, WM_CLASS), question(14, child))])
        for (child, one), kind, place in zip(popups, said[::2], said[1::2]):
            if child in came and None in (one, kind, place):
                shows = any(word in name for word in PREVIEWS)
            elif one[12] == 1:          # It can be drawn. One that only takes the mouse cannot.
                # MATE keeps a window of that class beside the display, where nobody sees it.
                shows = words(kind)[1].lower() in PREVIEWS and (place is None or common(
                    struct.unpack_from("=hhHH", place, 12), (0, 0, *screen)) is not None)
            else:
                shows = "kwin" in name and place is not None and extent(place) == screen
            if shows:
                return True
        return self.shell.shows_all(name)

    def about(self, window) -> list[bytes]:
        """The questions about a window whose answers `windows` takes together."""
        return [question(14, window), question(40, window, self.root, 0), question(3, window),
                question(self.shapes, window, 0, detail=8),
                *(self.held(window, name) for name in ABOUT)]

    def of_applications(self, windows: list[int]) -> list[int]:
        """Those of `windows`, and of the windows inside them, that say which application they are
        of, from back to front. A window manager can have put a frame around a window, and GNOME's
        has a class of its own."""
        kinds, within, level = {}, {}, windows
        for _ in range(4):
            said = self.ask([one for window in level
                             for one in (self.held(window, WM_CLASS), question(15, window))])
            kinds |= zip(level, map(content, said[::2]))
            within |= zip(level, map(inside, said[1::2]))
            level = [child for window in level for child in within[window]]

        def those(window):
            if kinds.get(window):
                yield window
            for child in within.get(window, ()):
                yield from those(child)
        return [one for window in windows for one in those(window)]


class Bus:
    """A connection to the session bus (D-Bus), for questions to the desktop. `seconds` is how long
    an answer may take. Everything here raises OSError where the bus or whoever is asked does not
    answer, and the connection is of no more use then."""

    def __init__(self, seconds: float):
        self.seconds = seconds
        self.socket, self.stream, self.lock = None, None, threading.Lock()
        self.serials = itertools.count(1)
        self.refused = False        # whether the last answer was an error

    def connect(self) -> None:
        self.socket = socket.socket(socket.AF_UNIX)
        self.socket.settimeout(self.seconds)
        self.socket.connect(bus_place())
        self.stream = self.socket.makefile("rb")
        self.socket.sendall(f"\0AUTH EXTERNAL {str(os.getuid()).encode().hex()}\r\n".encode())
        self.stream.readline()          # If it is a refusal, the bus ends the connection at BEGIN.
        self.socket.sendall(b"BEGIN\r\n")
        self.ask([("org.freedesktop.DBus", "/org/freedesktop/DBus", "org.freedesktop.DBus",
                   "Hello")])

    def close(self) -> None:
        for one in (self.stream, self.socket):
            if one:
                one.close()
        self.socket = self.stream = None

    def ask(self, calls: list[tuple]) -> list[bytes]:
        """What each call of a method (`call`) returned, or in its place a sentence why it did
        not."""
        self.socket.sendall(b"".join(call(next(self.serials), *one) for one in calls))
        return [self.answer() for _ in calls]

    def answer(self) -> bytes:
        while True:
            head = self.stream.read(16)
            if len(head) < 16:
                raise OSError("the session bus has gone")
            length, _serial, fields = struct.unpack_from("=III", head, 4)
            rest = self.stream.read(fields + -fields % 8 + length)
            # 2 is what a call returned and 3 an error. Anything else is something that nobody
            # asked for, as the name that the bus gives this program.
            if head[1] in (2, 3):
                self.refused = head[1] == 3
                return rest[len(rest) - length:]


class Shell(Bus):
    """The shell of GNOME or of Cinnamon, asked on the session bus.

    The shell also sends word when its view opens. But GNOME's does that when it has nothing else to
    do, which was up to a quarter of a second after the first windows could be seen, and Cinnamon's
    does not do it at all. A question is answered before the view is drawn."""

    def __init__(self):
        super().__init__(ANSWER_SECONDS)

    def shows_all(self, name: str) -> bool:
        """Whether the shell whose window manager has this name shows all windows at this moment.
        One that does not answer in time counts as doing so. One that is not on the bus does not,
        and neither does one that has no such view."""
        asked = next((asked for word, asked in SHELLS.items() if word in name), None)
        if asked is None:
            return False
        owner, path, views = asked
        with self.lock:
            try:
                if self.socket is None:
                    self.connect()
                return YES in self.ask([(owner, path, "org.freedesktop.DBus.Properties", "Get",
                                         owner, view) for view in views])
            except OSError as error:
                # The next look opens a new connection, so an answer that comes late is lost.
                self.close()
                return isinstance(error, TimeoutError)


class Settings(Bus):
    """The settings of xfce4-screensaver, asked of `xfconfd` on the session bus."""

    def __init__(self):
        super().__init__(ANSWER_SECONDS)

    def are_on(self, names: tuple[str, ...]) -> bool:
        """Whether none of these is switched off. One that nobody has changed is not there. Without
        an answer all are on: nothing is recorded behind a lock, whatever else fails."""
        if not names:
            return True
        with self.lock:
            try:
                if self.socket is None:
                    self.connect()
                return NO not in self.ask([
                    ("org.xfce.Xfconf", "/org/xfce/Xfconf", "org.xfce.Xfconf", "GetProperty",
                     "xfce4-screensaver", name) for name in names])
            except OSError:
                self.close()        # as in `Shell`
                return True


@dataclass(frozen=True)
class Shown:
    """What is known of a window that is on the display."""

    window: front.Window
    """The application is the second word of its class. The window hides nothing by itself."""
    first: str
    """The first word of its class, where it is another one than the second."""
    parts: list[tuple[int, int, int, int]]
    """The parts of the display in which it hides what is behind it."""


def rows(windows: list[Shown]) -> list[front.Window]:
    """The windows in the form of a look, in which two things of them have no place of their own. A
    list can name an application by either word of its class, so a window whose words differ has a
    row for each. And a window can hide what is behind it with a part of itself alone, so every part
    is a row without an application, behind the window that it belongs to."""
    found = []
    for one in windows:
        if one.first:
            found.append(replace(one.window, app=one.first, front=False))
        found.append(one.window)
        found += [front.Window("", "", "", part, True, False) for part in one.parts]
    return found


def question(request: int, *numbers: int, detail: int = 0) -> bytes:
    """A request of the X protocol by its number: 3 for the attributes of a window, 14 for its
    geometry, 15 for the windows inside it, 20 for what it holds under a name, and 40 for the place
    of a point of it in another window. An extension has one number for all of its requests, and
    `detail` says which of them it is: 8 of those about shapes for the shape of a window, 42 of
    those about screens for all of them, and of those about counters 1 for their names and 5 for
    the value of one."""
    return struct.pack(f"=BBH{len(numbers)}I", request, detail, 1 + len(numbers), *numbers)


def number_of(name: str, request: int = 16) -> bytes:
    """The request for the number that the X server gives a name, or with 98 an extension."""
    room = (len(name) + 3) // 4
    return struct.pack(f"=BxHHxx{4 * room}s", request, 2 + room, len(name), name.encode())


def bus_place() -> str:
    """Where the session bus listens: a path, or a name behind a NUL character. Raises OSError where
    the login names no such place."""
    address = os.environ.get("DBUS_SESSION_BUS_ADDRESS") or f"unix:path=/run/user/{os.getuid()}/bus"
    found = re.search(r"unix:(?:[^;]*,)?(path|abstract)=([^,;]*)", address)
    if found is None:
        raise OSError(f"the session bus is not on this computer: {address}")
    return ("\0" if found[1] == "abstract" else "") + unquote(found[2])


def call(serial: int, owner: str, path: str, interface: str, method: str, *words: str) -> bytes:
    """The call of a method on the session bus, with texts as its arguments. In a message each part
    begins at a multiple of four or eight bytes, and `path`, `interface`, `method` and `owner` go by
    the numbers 1, 2, 3 and 6."""
    def padded(data, step):
        return data + bytes(-len(data) % step)

    def held(text):
        return struct.pack("=I", len(text)) + text.encode() + b"\0"
    fields = body = b""
    for number, kind, value in ((1, b"o", path), (2, b"s", interface), (3, b"s", method),
                                (6, b"s", owner)):
        fields = padded(fields, 8) + bytes([number, 1]) + kind + b"\0" + held(value)
    if words:
        fields = padded(fields, 8) + b"\x08\x01g\0" + bytes([len(words)]) \
            + b"s" * len(words) + b"\0"
    for word in words:
        body = padded(body, 4) + held(word)
    order = b"l" if sys.byteorder == "little" else b"B"
    return struct.pack("=cBBBIII", order, 1, 0, 1, len(body), serial, len(fields)) \
        + padded(fields, 8) + body


# What an answer of the X server says. One that is missing says nothing.

def content(said: bytes | None) -> bytes | None:
    """What a window holds under the name it was asked for; None where it has nothing there."""
    if said is None or said[8:12] == bytes(4):
        return None
    [count] = struct.unpack_from("=I", said, 16)
    return said[32:32 + count * (said[1] // 8)]


def numbers(said: bytes | None) -> tuple[int, ...]:
    """The same, as numbers of 32 bits."""
    held = content(said) or b""
    return struct.unpack(f"={len(held) // 4}I", held[:len(held) // 4 * 4])


def text(said: bytes | None) -> str:
    return (content(said) or b"").decode("utf-8", "replace")


def words(said: bytes | None) -> tuple[str, str]:
    """The two words of a window's class. Where they are the same but for capital letters, the first
    is empty."""
    first, second, *_ = [*text(said).split("\0"), "", ""]
    return "" if first.lower() == second.lower() else first, second or first


@functools.cache
def name_of_a_snap(kind: str) -> str:
    """What the menu calls the program from a snap whose windows have the class `kind`, and nothing
    for any other program. Snap names the menu's file after the snap and the program in it, and
    Ubuntu's own Firefox takes that for its class, `firefox_firefox`.

    No other file is looked for, and none twice: a picture waits for the look that asks."""
    if "_" not in kind or "/" in kind:
        return ""
    try:
        said = (SNAPS / f"{kind}.desktop").read_text("utf-8", "replace")
    except OSError:
        return ""
    entry = said.partition("[Desktop Entry]")[2].partition("\n[")[0]
    name = re.search("^Name *= *(.*)", entry, re.MULTILINE)
    return name[1].strip() if name else ""


def inside(said: bytes | None) -> tuple[int, ...]:
    """The windows inside one, from back to front."""
    count = struct.unpack_from("=H", said, 16)[0] if said else 0
    return struct.unpack_from(f"={count}I", said, 32) if count else ()


def viewable(said: bytes) -> bool:
    """Whether a window is drawn, and every one that it is part of. One that only takes the mouse
    is not."""
    return said[26] == 2 and said[12] == 1


def extent(said: bytes) -> tuple[int, int]:
    return struct.unpack_from("=HH", said, 16)


def covers(geometry: bytes, corner: bytes, shape: bytes | None,
           holds: dict) -> tuple[tuple, list[tuple]]:
    """Where a window is on the display, with the frame that the window manager has put around it,
    and the parts in which nothing of what is behind it can be seen.

    Those are the parts that the window names, or all of it where it names none and its pixels have
    no transparency. Of both only what lies in its shape counts: a program can cut holes into its
    window, as for a frame around the whole screen."""
    (left, top), (width, height) = struct.unpack_from("=hh", corner, 12), extent(geometry)
    edges = numbers(holds["_NET_FRAME_EXTENTS"])
    edge = edges if len(edges) == 4 else (0, 0, 0, 0)       # left, right, top, bottom
    box = (left - edge[0], top - edge[2], width + edge[0] + edge[1], height + edge[2] + edge[3])
    region, whole = holds["_NET_WM_OPAQUE_REGION"], (0, 0, width, height)
    if numbers(holds["_NET_WM_WINDOW_OPACITY"]) not in ((), (0xFFFFFFFF,)):
        named = []
    elif content(region) is not None:
        named = list(zip(*[iter(numbers(region))] * 4))
    else:
        named = [whole] if geometry[1] != 32 else []        # its depth
    pieces = [whole] if shape is None else [
        struct.unpack_from("=hhHH", shape, 32 + 8 * number)
        for number in range(min(struct.unpack_from("=I", shape, 8)[0], PIECES))]
    parts = [part for one in named for piece in pieces if (part := common(one, piece))]
    if whole in parts:
        return box, [box]
    return box, [(left + x, top + y, wide, high) for x, y, wide, high in parts]


def common(one: tuple, other: tuple) -> tuple | None:
    """What two rectangles have in common, None where that is nothing."""
    left, top = max(one[0], other[0]), max(one[1], other[1])
    wide = min(one[0] + one[2], other[0] + other[2]) - left
    high = min(one[1] + one[3], other[1] + other[3]) - top
    return (left, top, wide, high) if wide > 0 and high > 0 else None
