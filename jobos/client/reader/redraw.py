"""Making a still browser window draw.

A hidden tab draws nothing by itself. The browser answers a request for a frame of such a
tab when the tab's window next draws, and a window that shows a still page does not draw.
Measured on an X11 desktop, a frame took 23.7 seconds while nothing was done and 0.34 seconds
while a few pixels of the window were drawn again.

`Redraw.during()` stands around the wait for a frame, a click or a key. A wait that is over
within a quarter of a second starts nothing, so a browser that draws by itself is left alone.
One that lasts has four pixels of each browser window drawn again, every quarter of a second
until it ends. `xrefresh` does that: the X server tells the browser that those pixels need
drawing. No input is sent, no focus moves, and the person sees nothing.

The place is ten pixels inside a corner of the part of a browser window that is on the
screen, at a corner that no window above it covers: without compositing the X server reports
nothing for a covered place. The windows are looked at once, at the first wait that lasts.

This is known for X11 only. Everywhere else nothing is drawn again, and `word` says why:

    x11              the redraw is in use
    off:system       not an X11 session of Linux
    off:display      the process has no display
    off:tools        `xrefresh`, `xprop` or `xwininfo` is missing
    off:window       no browser window shows a corner
    off:unreadable   the list of windows could not be read
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import subprocess
import sys
import threading
from typing import Iterable, Iterator, Mapping

AFTER = 0.25
"""Seconds a wait may last before the window is drawn again."""

EVERY = 0.25
"""Seconds from one redraw to the next."""

BROWSERS = ("Google-chrome", "Chromium", "Chromium-browser")
"""The window classes of the browsers whose windows are drawn again."""

PIXELS = 4
MARGIN = 10
"""The place is a square of `PIXELS`, `MARGIN` pixels inside the window's corner."""

TOOLS = ("xrefresh", "xprop", "xwininfo")

PATIENCE = 5
"""Seconds one of the tools may take. A tool that hangs must not hold the reader."""

Box = tuple[int, int, int, int]
"""Left, top, right and bottom, in pixels of the screen."""


def tool(name: str, env: Mapping[str, str]) -> list[str] | None:
    """The command of the X11 tool `name` on the `PATH` of `env`, or None without one."""
    found = shutil.which(name, path=env.get("PATH", ""))
    return [found] if found else None


def places(screen: Box, windows: Iterable[tuple[str, Box]]) -> list[str]:
    """Where to draw again, as `xrefresh` takes a place: one in each browser window that
    shows a corner. `windows` are the windows that are shown, the uppermost first, each with
    its class and its box."""
    above: list[Box] = []
    found = []
    for name, (left, top, right, bottom) in windows:
        shown = (max(left, screen[0]), max(top, screen[1]),
                 min(right, screen[2]), min(bottom, screen[3]))
        if name in BROWSERS:
            place = _corner(shown, above)
            if place:
                found.append(place)
        above.append(shown)
    return found


def _corner(shown: Box, above: list[Box]) -> str | None:
    """The first corner of `shown` whose place none of the boxes `above` covers."""
    left, top, right, bottom = shown
    if right - left < PIXELS + 2 * MARGIN or bottom - top < PIXELS + 2 * MARGIN:
        return None
    near_x, far_x = left + MARGIN, right - MARGIN - PIXELS
    near_y, far_y = top + MARGIN, bottom - MARGIN - PIXELS
    for x, y in ((near_x, near_y), (far_x, near_y), (near_x, far_y), (far_x, far_y)):
        if not any(a < x + PIXELS and x < c and b < y + PIXELS and y < d
                   for a, b, c, d in above):
            return f"{PIXELS}x{PIXELS}+{x}+{y}"
    return None


class _Unreadable(Exception):
    """A tool did not say what it was asked for."""


class Redraw:
    """Draws a few pixels of the browser's windows again while a wait lasts.

    `word` says whether that is done here, and `count` how often it was done. `after` and
    `every` are the seconds before the first redraw and between two; `env` and `platform`
    stand for the process's own in tests.
    """

    def __init__(self, after: float = AFTER, every: float = EVERY,
                 env: Mapping[str, str] | None = None, platform: str | None = None):
        self.after, self.every = after, every
        self.count = 0
        self.places: list[str] = []
        self._looked = False
        self._tools: dict[str, list[str]] = {}
        env = os.environ if env is None else env
        # The tools print in the language of their environment; they are read in one.
        self._env = dict(env, LC_ALL="C")
        self.word = self._ready(sys.platform if platform is None else platform, env)

    def _ready(self, platform: str, env: Mapping[str, str]) -> str:
        """What can be said before any window is looked at."""
        if (platform != "linux" or env.get("WAYLAND_DISPLAY")
                or env.get("XDG_SESSION_TYPE", "").lower() == "wayland"):
            return "off:system"
        if not env.get("DISPLAY"):
            return "off:display"
        for name in TOOLS:
            found = tool(name, env)
            if not found:
                return "off:tools"
            self._tools[name] = found
        return "x11"

    @contextlib.contextmanager
    def during(self) -> Iterator[None]:
        """Around the wait for one frame, click or key."""
        if self.word != "x11":
            yield
            return
        over = threading.Event()
        thread = threading.Thread(target=self._run, args=(over,), name="jobos-redraw",
                                  daemon=True)
        thread.start()
        try:
            yield
        finally:
            over.set()
            # A tool that hangs is not waited for: it ends at its own time limit.
            thread.join(1.0)

    def look(self) -> str:
        """Look at the windows now, unless that was done, and return `word`."""
        if self.word == "x11" and not self._looked:
            self._looked = True
            try:
                self.places = self._find()
            except _Unreadable:
                self.word = "off:unreadable"
            else:
                if not self.places:
                    self.word = "off:window"
        return self.word

    def _run(self, over: threading.Event) -> None:
        if over.wait(self.after):
            return
        if self.look() != "x11":
            return
        while not over.is_set():
            for place in self.places:
                try:
                    self._said("xrefresh", "-none", "-geometry", place)
                except _Unreadable:
                    continue
                self.count += 1
            over.wait(self.every)

    def _find(self) -> list[str]:
        """A place in each browser window that shows one."""
        screen = _box(self._said("xwininfo", "-root"))
        listed = self._said("xprop", "-root", "_NET_CLIENT_LIST_STACKING")
        if "#" not in listed:
            raise _Unreadable
        shown = []
        # The window manager lists its windows lowest first.
        for window in reversed(re.findall(r"0x[0-9a-fA-F]+", listed.split("#", 1)[1])):
            info = self._said("xwininfo", "-id", window)
            hints = self._said("xprop", "-id", window, "WM_CLASS", "_NET_WM_STATE")
            if (not re.search(r"^\s*Map State:\s*IsViewable\s*$", info, re.MULTILINE)
                    or "_NET_WM_STATE_HIDDEN" in hints):
                continue        # a window that is put away covers nothing
            named = re.search(r'^WM_CLASS\(STRING\) = "[^"]*", "([^"]*)"', hints, re.MULTILINE)
            shown.append((named.group(1) if named else "", _box(info)))
        return places(screen, shown)

    def _said(self, name: str, *arguments: str) -> str:
        """What the tool `name` prints. Raises `_Unreadable` when it fails or hangs."""
        try:
            done = subprocess.run(self._tools[name] + list(arguments), env=self._env,
                                  stdin=subprocess.DEVNULL, capture_output=True,
                                  encoding="utf-8", errors="replace", timeout=PATIENCE)
        except (OSError, subprocess.SubprocessError):
            raise _Unreadable from None
        if done.returncode != 0:
            raise _Unreadable
        return done.stdout


def _box(info: str) -> Box:
    """The box of the window that `xwininfo` describes in `info`."""
    found = [re.search(rf"^\s*{name}:\s*(-?\d+)\s*$", info, re.MULTILINE)
             for name in ("Absolute upper-left X", "Absolute upper-left Y", "Width", "Height")]
    if not all(found):
        raise _Unreadable
    x, y, width, height = (int(match.group(1)) for match in found)
    return x, y, x + width, y + height
