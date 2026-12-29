"""The face of JobOS's icon on a Linux desktop: a program that shows what `icon.py` has it show.

`icon.py` starts it (`command`) and talks with it over pipes, in lines of one JSON object each:

    to the face      {"show": {"state": "paused", "menu": [["text", "key", [...]], ...]}}
    from the face    {"place": true}    whether the desktop has a place for an icon, once and again
                                        when that changes

It knows no word of the menu and no rule. It ends when its input does. It ends after an error of its
own as well: an icon that stayed there and followed nothing would say for days what is no longer so.

The icon is an object on the bus of the session, by the protocol StatusNotifierItem. The panel, or
an extension of the desktop, is on the bus as the *watcher*, to which a program offers its icon. The
watcher can come later than this program, and comes anew when the panel is started again.

The program needs `gi`, the bindings of GLib. They are a package of the distribution, for the
distribution's own Python. That one can be older than the Python that JobOS needs, and it does not
find the package `jobos`. So this file imports nothing of JobOS, and `gi` only as a program.
"""

from __future__ import annotations

import functools
import html
import json
import math
import os
import subprocess
import sys
from pathlib import Path

SYSTEM_PYTHON = "/usr/bin/python3"
"""The distribution's interpreter, which can import the distribution's `gi`."""

WATCHER, WATCHER_PATH = "org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher"
ITEM, ITEM_PATH = "org.kde.StatusNotifierItem", "/StatusNotifierItem"
ITEM_HAS = f"""<node><interface name="{ITEM}">
<property name="Category" type="s" access="read"/><property name="Id" type="s" access="read"/>
<property name="Title" type="s" access="read"/><property name="Status" type="s" access="read"/>
<property name="IconName" type="s" access="read"/>
<property name="IconPixmap" type="a(iiay)" access="read"/>
<property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
<signal name="NewIcon"/><signal name="NewToolTip"/></interface></node>"""
"""What a panel can ask of the icon."""


# -- how it is started ---------------------------------------------------------------------------

def command() -> list[str]:
    """What starts this program. Empty where no Python of this computer has `gi`."""
    return next(([python, "-I", "-B", str(Path(__file__).resolve())]
                 for python in (SYSTEM_PYTHON, sys.executable) if _has_gi(python)), [])


def _has_gi(python: str) -> bool:
    try:
        tried = subprocess.run([python, "-I", "-c", "from gi.repository import Gio"],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL, timeout=20)
    except (OSError, subprocess.SubprocessError):
        return False
    return tried.returncode == 0


# -- the pictures --------------------------------------------------------------------------------

SIDES = 16, 22, 24, 32, 48
"""The sizes that a panel can choose from. Xfce's takes the largest and makes it smaller."""

RED, AMBER, GRAY = (220, 50, 47), (200, 120, 0), (128, 128, 128)
"""Each can be seen on a light and on a dark panel. What tells the states apart is the shape."""


# How far a place is outside of a shape, negative inside. The picture reaches from 0 to 1, to the
# right and down.

def _middle(x: float, y: float) -> float:
    return math.hypot(x - .5, y - .5)


def _ring(x: float, y: float) -> float:
    return abs(_middle(x, y) - .37) - .055


def _bar(x: float, y: float, left: float, top: float, right: float, bottom: float) -> float:
    return max(left - x, x - right, top - y, y - bottom)


def _line(x: float, y: float, a: tuple[float, float], b: tuple[float, float]) -> float:
    """A line with round ends, as wide as that of the ring."""
    wide, high = b[0] - a[0], b[1] - a[1]
    along = ((x - a[0]) * wide + (y - a[1]) * high) / (wide ** 2 + high ** 2)
    along = min(max(along, 0), 1)
    return math.hypot(x - a[0] - along * wide, y - a[1] - along * high) - .055


def _triangle(x: float, y: float) -> float:
    return max((abs(x - .5) * .86 - (y - .06) * .46) / math.hypot(.86, .46), y - .92)


def _mark(x: float, y: float) -> float:
    return min(_line(x, y, (.5, .38), (.5, .58)), math.hypot(x - .5, y - .76) - .062)


PICTURES = {
    "recording": (RED, lambda x, y: _middle(x, y) - .4),
    "left_out": (GRAY, lambda x, y: min(_ring(x, y), _line(x, y, (.13, .87), (.87, .13)))),
    "paused": (GRAY, lambda x, y: min(_bar(x, y, .2, .14, .4, .86), _bar(x, y, .6, .14, .8, .86))),
    "cannot": (AMBER, lambda x, y: max(_triangle(x, y), -_mark(x, y))),
    "stopped": (GRAY, _ring),
}
"""The color and the shape for each state."""


def picture(state: str, side: int) -> bytes:
    """The picture of a state, `side` pixels wide and as many high. Each pixel is four bytes, from
    the top left: how opaque it is, red, green and blue."""
    color, outside = PICTURES[state]
    pixels = bytearray()
    for row in range(side):
        for column in range(side):
            inside = .5 - side * outside((column + .5) / side, (row + .5) / side)
            pixels += bytes((round(255 * min(max(inside, 0), 1)), *color))
    return bytes(pixels)


# -- the program ---------------------------------------------------------------------------------

class Face:
    """The icon on the bus, and the lines of `icon.py`."""

    def __init__(self, bus: Gio.DBusConnection) -> None:
        self.bus, self.loop, self.status = bus, GLib.MainLoop(), 0
        self.rest = b""                     # of a line whose end has not come yet
        self.shown: dict | None = None      # the state and the menu
        self.place: bool | None = None      # as it was told
        self.watcher: str | None = None     # who it is on the bus
        self.name = f"{ITEM}-{os.getpid()}-1"

    def run(self) -> int:
        sys.excepthook = self.failed        # GLib prints what a call from it raises, and goes on
        GLib.io_add_watch(0, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, self.read)
        Gio.bus_watch_name_on_connection(self.bus, WATCHER, Gio.BusNameWatcherFlags.NONE,
                                         self.watcher_came, self.watcher_went)
        self.bus.signal_subscribe(WATCHER, WATCHER, None, WATCHER_PATH, None,
                                  Gio.DBusSignalFlags.NONE, self.look_for_a_place)
        self.loop.run()
        return self.status

    def failed(self, *error) -> None:
        sys.__excepthook__(*error)
        self.status = 1
        self.loop.quit()

    # -- the lines --

    def read(self, source: int, _condition) -> bool:
        data = os.read(source, 65536)
        if not data:
            self.loop.quit()
            return False
        *lines, self.rest = (self.rest + data).split(b"\n")
        for line in lines:
            for word, value in json.loads(line).items():
                {"show": self.show}[word](value)
        return True

    def tell(self, **line) -> None:
        os.write(1, json.dumps(line).encode("ascii") + b"\n")

    # -- the icon --

    def show(self, shown: dict) -> None:
        before, self.shown = self.shown, shown
        if before is None:
            about = Gio.DBusNodeInfo.new_for_xml(ITEM_HAS).interfaces[0]
            self.bus.register_object(ITEM_PATH, about, None, self.asked, None)
            Gio.bus_own_name_on_connection(self.bus, self.name, Gio.BusNameOwnerFlags.NONE,
                                           None, None)
            self.offer()
            return
        if shown["state"] != before["state"]:
            self.bus.emit_signal(None, ITEM_PATH, ITEM, "NewIcon", None)
        if shown["menu"][0][0] != before["menu"][0][0]:
            self.bus.emit_signal(None, ITEM_PATH, ITEM, "NewToolTip", None)

    def asked(self, _bus, _sender, _path, _interface, name: str) -> GLib.Variant:
        if name == "IconPixmap":
            return _pictures(self.shown["state"])
        if name == "ToolTip":
            # By the protocol this text can be marked up as HTML is.
            first = html.escape(self.shown["menu"][0][0], quote=False)
            return GLib.Variant("(sa(iiay)ss)", ("", [], "JobOS", first))
        return GLib.Variant("s", {"Category": "ApplicationStatus", "Id": "jobos",
                                  "Title": "JobOS", "Status": "Active", "IconName": ""}[name])

    # -- its place --

    def watcher_came(self, _bus, _name, owner: str) -> None:
        self.watcher = owner
        self.offer()
        self.look_for_a_place()

    def watcher_went(self, _bus, _name) -> None:
        self.watcher = None
        self.has_a_place(False)

    def offer(self) -> None:
        """Offer the icon to the watcher, once there is one and there is something to show."""
        if self.watcher and self.shown:
            self.bus.call(self.watcher, WATCHER_PATH, WATCHER, "RegisterStatusNotifierItem",
                          GLib.Variant("(s)", (self.name,)), None,
                          Gio.DBusCallFlags.NO_AUTO_START, -1, None, None)

    def look_for_a_place(self, *_signal) -> None:
        """Ask the watcher whether somebody shows the icons that it is offered. On some desktops
        that is another program."""
        def answered(bus, result) -> None:
            try:
                [there] = bus.call_finish(result).unpack()
            except GLib.Error:
                there = False
            self.has_a_place(there)

        if self.watcher:
            self.bus.call(self.watcher, WATCHER_PATH, "org.freedesktop.DBus.Properties", "Get",
                          GLib.Variant("(ss)", (WATCHER, "IsStatusNotifierHostRegistered")), None,
                          Gio.DBusCallFlags.NO_AUTO_START, -1, None, answered)

    def has_a_place(self, there: bool) -> None:
        if there != self.place:
            self.place = there
            self.tell(place=there)


@functools.lru_cache(maxsize=None)
def _pictures(state: str) -> GLib.Variant:
    """The pictures of a state for the bus. They are kept, because a panel asks for them again and
    again, and making them takes some hundredths of a second."""
    return GLib.Variant("a(iiay)", [(side, side, picture(state, side)) for side in SIDES])


def main() -> int:
    try:
        bus = Gio.bus_get_sync(Gio.BusType.SESSION)
    except GLib.Error as error:
        print(f"jobos: the bus of the session does not answer: {error.message}", file=sys.stderr)
        return 1
    return Face(bus).run()


if __name__ == "__main__":
    import gi

    gi.require_version("Gio", "2.0")
    from gi.repository import Gio, GLib

    sys.exit(main())
