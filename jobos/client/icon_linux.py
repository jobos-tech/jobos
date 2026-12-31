"""The face of JobOS's icon on a Linux desktop: a program that shows what `icon.py` has it show.

`icon.py` starts it (`command`) and talks with it over pipes, in lines of one JSON object each:

    to the face      {"show": {"state": "paused", "menu": [["text", "key", [...]], ...]}}
                     {"say": {"title": "...", "text": "..."}}
    from the face    {"place": true}    whether the desktop has a place for an icon, once and again
                                        when that changes
                     {"chosen": "page"} the key of what was chosen in the menu. Before the menu is
                                        read it is "open", which a `show` answers
                     {"token": "..."}   what the desktop gives with a click, before the line of what
                                        was chosen. A window that is opened with it may come to the
                                        front
                     {"idle": 3.2}      the seconds since the last key or movement of the mouse,
                                        every fifteen seconds, and null where nobody tells them

It knows no word of the menu and no rule. A `say` can have `keep` beside its text, which asks for a
notification to be kept for as long as the system shows none. No desktop tells whether it has shown
one, so that is passed over here. The program ends when its input does. It ends after an error of
its own as well: an icon that stayed there and followed nothing would say for days what is no longer
so.

The icon is an object on the bus of the session, by the protocol StatusNotifierItem. The panel, or
an extension of the desktop, is on the bus as the *watcher*, to which a program offers its icon. The
watcher can come later than this program, and comes anew when the panel is started again. The menu
is a second object, by the protocol com.canonical.dbusmenu, and the panel draws it.

The program needs `gi`, the bindings of GLib. They are a package of the distribution, for the
distribution's own Python. That one can be older than the Python that JobOS needs, and it does not
find the package `jobos`. So this file imports nothing of JobOS, and `gi` only as a program.
"""

from __future__ import annotations

import collections
import ctypes
import functools
import html
import json
import math
import os
import runpy
import subprocess
import sys
import textwrap
import time
import warnings
from pathlib import Path
from typing import Callable

SYSTEM_PYTHON = "/usr/bin/python3"
"""The distribution's interpreter, which can import the distribution's `gi`."""

PROPERTIES = "org.freedesktop.DBus.Properties"
NOTIFIES = "org.freedesktop.Notifications"
WATCHER, WATCHER_PATH = "org.kde.StatusNotifierWatcher", "/StatusNotifierWatcher"
ITEM, ITEM_PATH = "org.kde.StatusNotifierItem", "/StatusNotifierItem"
ITEM_HAS = f"""<node><interface name="{ITEM}">
<property name="Category" type="s" access="read"/><property name="Id" type="s" access="read"/>
<property name="Title" type="s" access="read"/><property name="Status" type="s" access="read"/>
<property name="IconName" type="s" access="read"/>
<property name="IconPixmap" type="a(iiay)" access="read"/>
<property name="ToolTip" type="(sa(iiay)ss)" access="read"/>
<property name="ItemIsMenu" type="b" access="read"/><property name="Menu" type="o" access="read"/>
<method name="ProvideXdgActivationToken"><arg name="token" type="s" direction="in"/></method>
<signal name="NewIcon"/><signal name="NewToolTip"/></interface></node>"""
"""What a panel can ask of the icon, and what it can give it. GNOME leaves a window behind the
others that a program opens by itself. The token is how it knows the click that opens it."""

MENU, MENU_PATH = "com.canonical.dbusmenu", "/Menu"
MENU_HAS = f"""<node><interface name="{MENU}">
<property name="Version" type="u" access="read"/><property name="Status" type="s" access="read"/>
<method name="GetLayout"><arg type="i" direction="in"/><arg type="i" direction="in"/>
<arg type="as" direction="in"/><arg type="u" direction="out"/>
<arg type="(ia{{sv}}av)" direction="out"/></method>
<method name="GetGroupProperties"><arg type="ai" direction="in"/><arg type="as" direction="in"/>
<arg type="a(ia{{sv}})" direction="out"/></method>
<method name="Event"><arg type="i" direction="in"/><arg type="s" direction="in"/>
<arg type="v" direction="in"/><arg type="u" direction="in"/></method>
<method name="EventGroup"><arg type="a(isvu)" direction="in"/><arg type="ai" direction="out"/>
</method>
<method name="AboutToShow"><arg type="i" direction="in"/><arg type="b" direction="out"/></method>
<method name="AboutToShowGroup"><arg type="ai" direction="in"/><arg type="ai" direction="out"/>
<arg type="ai" direction="out"/></method>
<signal name="LayoutUpdated"><arg type="u"/><arg type="i"/></signal></interface></node>"""
"""What a panel can ask of the menu. Xfce's uses the two methods for a group where others use those
for one item, and shows a menu without them all the same, whose items then do nothing."""

LINE_MOST = 64
"""How many characters of a sentence stand in one line of the menu, which is as wide as its widest
item."""

MARK = 128
"""How many pixels wide JobOS's picture beside a notification is. A desktop makes it smaller."""

OPEN_MS = 500
"""How long an opening menu waits for what is new. It comes within some hundredths of a second."""

IDLE_SECONDS = 15
"""How often the age of the last key is told."""

ASK_MS = 2000
"""How long somebody who may know it can take to answer."""

NO_PLACE = ("This desktop has no place for JobOS's icon. On GNOME the extension AppIndicator gives "
            "it one.")
NO_BINDINGS = ("JobOS's icon needs a Python with the GLib bindings, which this computer lacks, so "
               "nobody tells you when the recording stops. Debian and Ubuntu: sudo apt install "
               "python3-gi, then run `jobos client icon on`.")


# -- how it is started ---------------------------------------------------------------------------

def command() -> list[str]:
    """What starts this program. Empty where no Python of this computer has `gi`."""
    return next(([python, "-I", "-B", str(Path(__file__).resolve())]
                 for python in (SYSTEM_PYTHON, sys.executable) if _has_gi(python)), [])


def missing(place: bool | None) -> str:
    """What this computer lacks for the icon, in sentences for the person, and nothing where it
    lacks nothing. `place` is what this program has told of it, None where it does not run or has
    not told of it yet."""
    if place is None and not command():
        return NO_BINDINGS
    return NO_PLACE if place is False else ""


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


# -- the menu ------------------------------------------------------------------------------------

class Menu:
    """The items of the menu under the numbers by which a panel knows them. An item is its text, its
    key and the items below it. The number 0 is the menu itself.

    An item keeps its number for as long as this program runs, and no other one ever gets it. A
    panel goes on showing the menu of a moment ago until it has fetched the new one, and a click on
    it then does what the person has read. The panel of GNOME fetches the properties of a number
    once, so whatever they are made of tells one item from another.
    """

    def __init__(self) -> None:
        self.revision = 0
        self.items: list = []
        self.keys = [""]                    # of every item so far, by its number
        self._numbers: dict[tuple, int] = {}
        self._now: dict[int, tuple[dict, list[int]]] = {}   # the properties and what is below

    def change(self, items: list) -> bool:
        """Have these items in the menu. Whether that has changed it."""
        if items == self.items:
            return False
        self.items, self._now, self.revision = items, {}, self.revision + 1
        self._enter(0, {}, items)
        return True

    def _enter(self, number: int, properties: dict, items: list) -> None:
        if items:
            properties["children-display"] = GLib.Variant("s", "submenu")
        below, alike = [], collections.Counter()
        for text, key, items_below in _in_lines(items):
            # Two items of one menu can look the same, as the lines between the groups do.
            alike[text, key] += 1
            what = number, text, key, bool(items_below), alike[text, key]
            if what not in self._numbers:
                self._numbers[what] = len(self.keys)
                self.keys.append(key)
            below.append(self._numbers[what])
            self._enter(below[-1], _properties(text, key, items_below), items_below)
        self._now[number] = properties, below

    def layout(self, number: int, depth: int) -> tuple:
        """An item with as many levels below it as `depth` says, all of them for one below zero.
        Raises `KeyError` where there is no such item now."""
        properties, below = self._now[number]
        return number, properties, [GLib.Variant("(ia{sv}av)", self.layout(one, depth - 1))
                                    for one in below if depth]

    def properties(self, numbers: list[int]) -> list[tuple]:
        """Those of these items, and of all for none. One that is not there now is left out."""
        return [(one, self._now[one][0]) for one in numbers or self._now if one in self._now]


def _in_lines(items: list) -> list:
    """The items, with a sentence that is too long for one line in several."""
    return [each for text, key, below in items for each in (
        [[line, "", []] for line in textwrap.wrap(text, LINE_MOST, break_on_hyphens=False)]
        if text and not key and not below else [[text, key, below]])]


def _properties(text: str, key: str, below: list) -> dict:
    if not text:
        return {"type": GLib.Variant("s", "separator")}
    # A single underscore marks the letter by which a key chooses the item.
    found = {"label": GLib.Variant("s", text.replace("_", "__"))}
    if not key and not below:
        found["enabled"] = GLib.Variant("b", False)
    return found


# -- the last key --------------------------------------------------------------------------------

def _idle(bus: Gio.DBusConnection) -> float | None:
    """The seconds since the last key or movement of the mouse, None where nobody tells them."""
    try:
        return _asked(bus, "org.gnome.Mutter.IdleMonitor", "/org/gnome/Mutter/IdleMonitor/Core",
                      "org.gnome.Mutter.IdleMonitor", "GetIdletime")[0] / 1000
    except GLib.Error:
        pass        # no GNOME
    # A program that starts at login is there before the display, and learns of it from the service
    # manager, which the desktop has told. The X server of a login on Wayland hears of the keys that
    # are typed into its own windows alone, so what it says is wrong.
    login = _login(bus)
    if login.get("DISPLAY") and not login.get("WAYLAND_DISPLAY"):
        return _idle_by_x(login["DISPLAY"], login.get("XAUTHORITY"))
    try:
        [found] = _asked(Gio.bus_get_sync(Gio.BusType.SYSTEM), "org.freedesktop.login1",
                         "/org/freedesktop/login1/session/auto", PROPERTIES, "GetAll",
                         "(s)", "org.freedesktop.login1.Session")
    except GLib.Error:
        return None
    return time.time() - found["IdleSinceHint"] / 1_000_000 if found["IdleHint"] else None


def _asked(bus: Gio.DBusConnection, name: str, path: str, interface: str, method: str,
           kind: str = "()", *words: str) -> tuple:
    """The answer of another program. Raises `GLib.Error` where there is none."""
    return bus.call_sync(name, path, interface, method, GLib.Variant(kind, words), None,
                         Gio.DBusCallFlags.NO_AUTO_START, ASK_MS, None).unpack()


def _login(bus: Gio.DBusConnection) -> dict[str, str]:
    """The variables that every program of the login's service manager starts with by now."""
    try:
        [found] = _asked(bus, "org.freedesktop.systemd1", "/org/freedesktop/systemd1", PROPERTIES,
                         "Get", "(ss)", "org.freedesktop.systemd1.Manager", "Environment")
    except GLib.Error:
        return {}
    return dict(one.partition("=")[::2] for one in found)


class _Value(ctypes.Structure):
    _fields_ = [("high", ctypes.c_int), ("low", ctypes.c_uint)]


class _Counter(ctypes.Structure):
    _fields_ = [("name", ctypes.c_char_p), ("number", ctypes.c_ulong), ("step", _Value)]


def _idle_by_x(display: str, authority: str | None) -> float | None:
    """What the X server says, by the counter that its extension SYNC has for it. Each question has
    a connection of its own. The library for X ends a program whose connection breaks off, and the
    server ends with each login."""
    try:
        x, extensions = ctypes.CDLL("libX11.so.6"), ctypes.CDLL("libXext.so.6")
    except OSError:
        return None
    x.XOpenDisplay.restype = ctypes.c_void_p
    counters = extensions.XSyncListSystemCounters
    counters.restype = ctypes.POINTER(_Counter)
    os.environ["XAUTHORITY"] = authority or os.path.expanduser("~/.Xauthority")
    connection = ctypes.c_void_p(x.XOpenDisplay(display.encode()))
    if not connection:
        return None
    try:
        one, other, count, value = ctypes.c_int(), ctypes.c_int(), ctypes.c_int(), _Value()
        if not (extensions.XSyncQueryExtension(connection, ctypes.byref(one), ctypes.byref(other))
                and extensions.XSyncInitialize(connection, ctypes.byref(one),
                                               ctypes.byref(other))):
            return None
        found = counters(connection, ctypes.byref(count))
        numbers = [each.number for each in found[:count.value] if each.name == b"IDLETIME"]
        extensions.XSyncFreeSystemCounterList(found)
        if not numbers or not extensions.XSyncQueryCounter(
                connection, ctypes.c_ulong(numbers[0]), ctypes.byref(value)):
            return None
        return ((value.high << 32) + value.low) / 1000
    finally:
        x.XCloseDisplay(connection)


# -- the program ---------------------------------------------------------------------------------

class Face:
    """The icon on the bus, and the lines of `icon.py`."""

    def __init__(self, bus: Gio.DBusConnection) -> None:
        self.bus, self.loop, self.status = bus, GLib.MainLoop(), 0
        self.rest = b""                     # of a line whose end has not come yet
        self.shown: dict | None = None      # the state and the menu
        self.menu = Menu()
        self.opening: list[tuple[int, Callable[[bool], None]]] = []
        self.place: bool | None = None      # as it was told
        self.watcher: str | None = None     # who it is on the bus
        self.name = f"{ITEM}-{os.getpid()}-1"
        # The file that draws the picture needs Python's own modules alone, so it runs by its path.
        # It runs now, because an update can replace it at any later moment.
        draw = runpy.run_path(str(Path(__file__).with_name("mark.py")))["rgba"]
        self.mark = GLib.Variant("(iiibiiay)", (MARK, MARK, 4 * MARK, True, 8, 4, draw(MARK)))

    def run(self) -> int:
        sys.excepthook = self.failed        # GLib prints what a call from it raises, and goes on
        GLib.io_add_watch(0, GLib.PRIORITY_DEFAULT, GLib.IO_IN | GLib.IO_HUP, self.read)
        Gio.bus_watch_name_on_connection(self.bus, WATCHER, Gio.BusNameWatcherFlags.NONE,
                                         self.watcher_came, self.watcher_went)
        self.bus.signal_subscribe(WATCHER, WATCHER, None, WATCHER_PATH, None,
                                  Gio.DBusSignalFlags.NONE, self.look_for_a_place)
        self.tell_idle()
        GLib.timeout_add_seconds(IDLE_SECONDS, self.tell_idle)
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
                {"show": self.show, "say": self.say}[word](value)
        return True

    def tell(self, **line) -> None:
        os.write(1, json.dumps(line).encode("ascii") + b"\n")

    def tell_idle(self) -> bool:
        self.tell(idle=_idle(self.bus))
        return True         # to GLib: once more

    # -- the word of the system --

    def say(self, word: dict) -> None:
        def answered(bus, result) -> None:
            try:
                bus.call_finish(result)
            except GLib.Error as error:
                print(f"jobos: the desktop has shown no notification: {error.message}",
                      file=sys.stderr)

        # By the protocol the text can be marked up as HTML is, and the title cannot.
        text = html.escape(word["text"], quote=False)
        self.bus.call(NOTIFIES, "/org/freedesktop/Notifications", NOTIFIES, "Notify",
                      GLib.Variant("(susssasa{sv}i)", ("JobOS", 0, "", word["title"], text, [],
                                                       {"image-data": self.mark}, -1)),
                      None, Gio.DBusCallFlags.NONE, -1, None, answered)

    # -- the icon --

    def show(self, shown: dict) -> None:
        before, self.shown = self.shown, shown
        if self.menu.change(shown["menu"]) and before is not None:
            self.bus.emit_signal(None, MENU_PATH, MENU, "LayoutUpdated",
                                 GLib.Variant("(ui)", (self.menu.revision, 0)))
        self.opened()
        if before is None:
            with warnings.catch_warnings():
                # GLib 2.84 calls this function deprecated, and an older GLib does not have the one
                # that it names in its place. A newer PyGObject would write that into the log.
                warnings.simplefilter("ignore", DeprecationWarning)
                for path, has in ((ITEM_PATH, ITEM_HAS), (MENU_PATH, MENU_HAS)):
                    self.bus.register_object(path, Gio.DBusNodeInfo.new_for_xml(has).interfaces[0],
                                             self.called, self.asked, None)
            Gio.bus_own_name_on_connection(self.bus, self.name, Gio.BusNameOwnerFlags.NONE,
                                           None, None)
            self.offer()
            return
        if shown["state"] != before["state"]:
            self.bus.emit_signal(None, ITEM_PATH, ITEM, "NewIcon", None)
        if shown["menu"][0][0] != before["menu"][0][0]:
            self.bus.emit_signal(None, ITEM_PATH, ITEM, "NewToolTip", None)

    def asked(self, _bus, _sender, _path, interface: str, name: str) -> GLib.Variant:
        if name == "IconPixmap":
            return _pictures(self.shown["state"])
        if name == "ToolTip":
            # By the protocol this text can be marked up as HTML is.
            first = html.escape(self.shown["menu"][0][0], quote=False)
            return GLib.Variant("(sa(iiay)ss)", ("", [], "JobOS", first))
        return GLib.Variant(*{
            "Category": ("s", "ApplicationStatus"), "Id": ("s", "jobos"), "Title": ("s", "JobOS"),
            "IconName": ("s", ""), "ItemIsMenu": ("b", True), "Menu": ("o", MENU_PATH),
            "Version": ("u", 3),
            "Status": ("s", "Active" if interface == ITEM else "normal")}[name])

    # -- the menu --

    def called(self, _bus, _sender, _path, _interface, method: str, words: GLib.Variant,
               answer: Gio.DBusMethodInvocation) -> None:
        def give(kind: str, *values) -> None:
            answer.return_value(GLib.Variant(kind, values))

        given = words.unpack()
        if method == "GetLayout":
            try:
                give("(u(ia{sv}av))", self.menu.revision, self.menu.layout(*given[:2]))
            except KeyError:
                answer.return_dbus_error(f"{MENU}.Error", "The menu has no such item.")
        elif method == "GetGroupProperties":
            give("(a(ia{sv}))", self.menu.properties(given[0]))
        elif method == "AboutToShow":
            self.opens(given, lambda new: give("(b)", new))
        elif method == "AboutToShowGroup":
            self.opens(given[0], lambda new: give("(aiai)", [0] if new else [], []))
        elif method == "Event":
            self.happened(given)
            give("()")
        elif method == "ProvideXdgActivationToken":
            self.tell(token=given[0])
            give("()")
        else:
            for event in given[0]:
                self.happened(event)
            give("(ai)", [])

    def happened(self, event: tuple) -> None:
        number, what, *_ = event
        key = self.menu.keys[number] if 0 < number < len(self.menu.keys) else ""
        if what == "clicked" and key:
            self.tell(chosen=key)

    def opens(self, numbers: list[int], answer: Callable[[bool], None]) -> None:
        """A panel is about to show the items below these. `answer` tells it whether it has to fetch
        them again. What stands in the menu can be two seconds old, so `icon.py` is asked first."""
        if 0 not in numbers:
            answer(False)
            return
        self.opening.append((self.menu.revision, answer))
        self.tell(chosen="open")
        GLib.timeout_add(OPEN_MS, self.opened)

    def opened(self) -> bool:
        """Answer every panel that waits, because something new has come or nothing will."""
        while self.opening:
            revision, answer = self.opening.pop()
            answer(revision != self.menu.revision)
        return False        # to GLib: not once more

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
            self.bus.call(self.watcher, WATCHER_PATH, PROPERTIES, "Get",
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
