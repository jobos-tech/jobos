"""The icon of JobOS in the tray of Windows, as a program of its own.

`icon.py` starts it (`command`) with a pipe at its standard input and one at its standard output,
and has it show what it is given. The words, the order of the items and what a click does are
`icon.py`'s. This program knows none of them. Each line on a pipe is one JSON object:

    {"show": {"state": "paused", "menu": [["text", "key", [...]], ...]}}    to this program
    {"say": {"title": "...", "text": "...", "keep": true}}                  a word of the system

An item of the menu is its text, its key and the items of the menu below it. One without a key says
something or has a menu below it, and one without a text is the line between two groups. The first
sentence is also the tip of the icon, which a screen reader reads out. A word with `keep` is true
later as well.

    {"place": true}             from this program: whether the icon is in the tray, once and again
                                when that changes
    {"chosen": "pause 1800"}    the key of what was chosen in the menu. Before the menu is seen it
                                is "open", which a `show` answers
    {"idle": 3.2}               every fifteen seconds, those since the last key or movement of the
                                mouse, null where Windows does not tell them
    {"said": false}             that a word without `keep` was not shown

It ends when its standard input does, which Windows closes with the process that has the other
end, however that ends. It also ends when somebody closes its window (`request_stop`). At its end
it takes the icon out of the tray, where one that is left behind stays until the mouse passes
over it.

The tray belongs to Explorer, which forgets every icon when it ends and tells each window when it
is there again. It tells only windows at the top, so this program has one, which nobody sees.

Windows signs a word of the system with the name of the program that gives it, and that is Python.
It takes JobOS's name and picture from a key of the registry, which this program writes when it
starts (`take_name`) and `forget_name` takes away. Windows 11 keeps none of these words in its
notification center, and loses those that come while it shows none, as while a program fills the
screen. So this program gives none then (`shows_words`): it keeps one that is true later as well,
and says of another one that it was not shown.

The system's libraries are reached through `ctypes` alone, by the recorder's way of calling them,
and only inside the functions that use them, so the module imports on every system.
"""

from __future__ import annotations

import ctypes
import functools
import json
import math
import os
import queue
import struct
import sys
import textwrap
import threading
import time
import zlib
from ctypes import byref, c_int, c_short, c_uint32, c_ushort, c_void_p, c_wchar_p
from pathlib import Path
from typing import BinaryIO

from jobos import autostart, files, paths
from jobos.client import mark
from jobos.client.recorder.windows import WindowClass, function, last_error

WINDOWS = sys.platform == "win32"

LINES = 0x8001
"""The message with which the thread that reads the lines wakes the window (WM_APP + 1)."""
CLICKED = 0x8002
"""The message by which Explorer tells what was done with the icon (WM_APP + 2)."""
CLOSE, SCREEN, TIMER = 0x0010, 0x007E, 0x0113       # WM_CLOSE, WM_DISPLAYCHANGE, WM_TIMER

OPENS = 0x007B, 0x0400, 0x0401
"""What opens the menu: WM_CONTEXTMENU, NIN_SELECT and NIN_KEYSELECT, by which either mouse button
and the keyboard arrive. The buttons are told one by one as well, before these."""

PAGES = "page", "tasks"
"""The keys of the items for which another process opens the page in a browser. Windows lets a
program come to the front only where the one that the person has just used allows it. Without that
the page opens behind the window in front, and no more than a button in the task bar tells of it."""

ADD, CHANGE, REMOVE, TAKE_KEYBOARD, TAKE_VERSION = range(5)
"""What the taskbar is told of the icon: NIM_ADD, NIM_MODIFY, NIM_DELETE, NIM_SETFOCUS and
NIM_SETVERSION."""

AS_SHOWN = 0x01 | 0x02 | 0x04 | 0x80
"""The fields that say what is shown: NIF_MESSAGE, NIF_ICON, NIF_TIP and NIF_SHOWTIP, without which
version 4 shows no tip."""

WITH_WORD = 0x10 | 0x80
"""The fields of a word of the system: NIF_INFO, and NIF_SHOWTIP for the tip, which stays."""

NUMBER = 0x4A4F
"""The number of the icon. Windows remembers where a person has dragged an icon by the file of its
program and this number, and the program is Python, which can show icons of others too."""

LOOK_SECONDS = 15
"""How often the window looks whether the icon has a place in the tray, and the right size."""

OPEN_SECONDS = 0.5
"""How long a menu that is about to open waits for the newest state, which comes within some
milliseconds. Without it the menu shows what is known."""

WIDE = 60
"""How many letters a line of the menu has at most where it only says something. The menu is as wide
as its widest line."""

NAMES = r"Software\Classes\AppUserModelId"
"""The key in the person's part of the registry in which Windows looks for the name and the picture
of a program, by the program's identifier."""

MARK = 128
"""The size of the picture that stands beside the name, in places along each side. Windows makes it
smaller."""

PROCEDURE = getattr(ctypes, "WINFUNCTYPE", ctypes.CFUNCTYPE)(
    ctypes.c_ssize_t, c_void_p, c_uint32, ctypes.c_size_t, ctypes.c_ssize_t)
"""What receives the messages of a window: the window, the message, and its two parameters."""

MAKE_ICON = c_void_p, ctypes.c_char_p, c_uint32, c_int, c_uint32, c_int, c_int, c_uint32
"""The types of `CreateIconFromResourceEx`, that of its result first."""


class IconData(ctypes.Structure):
    """NOTIFYICONDATAW. Its texts are numbers of 16 bits, which `write` fills in."""

    _fields_ = [("size", c_uint32), ("window", c_void_p), ("number", c_uint32),
                ("flags", c_uint32), ("message", c_uint32), ("icon", c_void_p),
                ("tip", c_ushort * 128), ("state", c_uint32), ("state_mask", c_uint32),
                ("info", c_ushort * 256), ("version", c_uint32), ("title", c_ushort * 64),
                ("info_flags", c_uint32), ("guid", ctypes.c_ubyte * 16), ("balloon", c_void_p)]


# -- how it is started and ended ---------------------------------------------------------------

def command() -> list[str]:
    """What starts this program: the Python of this installation that opens no console window."""
    return [str(Path(autostart._python()).with_name("pythonw.exe")), "-P", "-B", "-m",
            "jobos.client.icon_windows"]


def window_name() -> str:
    """The name of the window's class, by which the icon of this copy of JobOS is found. A second
    copy on the account has one of its own, as its entries for a start at login have."""
    suffix = autostart._suffix()
    return f"JobOS icon{' ' + suffix if suffix else ''}"


def request_stop() -> bool:
    """Ask the icon of this copy of JobOS to end. Whether there was one to ask.

    It is gone a moment later, so a caller that has to wait for the end asks again until the answer
    is False.
    """
    if not WINDOWS:
        return False
    window = function("user32", "FindWindowW", c_void_p, c_wchar_p, c_wchar_p)(window_name(), None)
    if window:
        _post(window, CLOSE)
    return bool(window)


def _post(window: int, message: int) -> None:
    function("user32", "PostMessageW", c_int, c_void_p, c_uint32, ctypes.c_size_t,
             ctypes.c_ssize_t)(window, message, 0, 0)


# -- its name ------------------------------------------------------------------------------------

def identifier() -> str:
    """What Windows knows this program by where it shows its notifications. Each copy of JobOS has
    one of its own, so that none takes the name of another away."""
    suffix = autostart._suffix()
    return f"tech.jobos.icon{'.' + suffix if suffix else ''}"


def name_key() -> str:
    """The key of the registry for this copy's name, below the part of the person."""
    return rf"{NAMES}\{identifier()}"


def take_name() -> None:
    """Have Windows sign the notifications of this program with JobOS's name and picture. Where the
    disk or the registry refuses that, they stay signed as those of Python, and their titles have
    JobOS's name in them. It has to be called before the program has a window."""
    winreg, picture = autostart._winreg(), paths.dirs().state / "front" / "icon.png"
    try:
        files.write_atomic(picture, mark.png(MARK))
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, name_key()) as key:
            winreg.SetValueEx(key, "DisplayName", 0, winreg.REG_SZ, "JobOS")
            winreg.SetValueEx(key, "IconUri", 0, winreg.REG_SZ, str(picture))
    except OSError:
        return
    function("shell32", "SetCurrentProcessExplicitAppUserModelID", ctypes.c_long, c_wchar_p)(
        identifier())


def forget_name() -> None:
    """Take what `take_name` has written out of the registry."""
    winreg = autostart._winreg()
    try:
        winreg.DeleteKey(winreg.HKEY_CURRENT_USER, name_key())
    except FileNotFoundError:
        pass


def shows_words() -> bool:
    """Whether Windows shows notifications at this moment. It does not while a program fills the
    screen and while that is locked, and it keeps none of this program's for later. Of "Do not
    disturb" it tells nothing here. Where it does not answer, a word is given all the same."""
    state = c_int()
    refused = function("shell32", "SHQueryUserNotificationState", ctypes.c_long, c_void_p)(
        byref(state))
    # QUNS_ACCEPTS_NOTIFICATIONS. QUNS_APP is no yes: Windows 11 says it only while an application
    # of the Store fills the screen, as its own player of films does, and shows none then.
    return bool(refused) or state.value == 5


def idle() -> float | None:
    """The seconds since the last key or movement of the mouse. None where Windows does not tell
    them."""
    last = (c_uint32 * 2)(8)        # LASTINPUTINFO: its size, and the moment
    if not function("user32", "GetLastInputInfo", c_int, c_void_p)(last):
        return None
    now = function("kernel32", "GetTickCount", c_uint32)()
    # Both are milliseconds since the start of Windows, which begin anew after 49 days.
    return (now - last[1]) % (1 << 32) / 1000


# -- the pictures --------------------------------------------------------------------------------

RED, AMBER, GRAY = (220, 50, 47), (200, 120, 0), (128, 128, 128)
"""Each can be seen on a light and on a dark taskbar. What tells the states apart is the shape."""


def _ring(x: float, y: float) -> bool:
    return 4.6 <= math.hypot(x - 8, y - 8) <= 6.6


def _sign(x: float, y: float) -> bool:
    """A triangle with one corner at the top, and an exclamation mark left open in it."""
    exclamation = abs(x - 8) <= 1 and (6 <= y <= 10 or 11 <= y <= 13)
    return 1.5 <= y <= 15 and abs(x - 8) <= 0.5 + (y - 1.5) * 0.48 and not exclamation


PICTURES = {
    "recording": (RED, lambda x, y: math.hypot(x - 8, y - 8) <= 6.6),
    "left_out": (GRAY, lambda x, y: _ring(x, y) or (abs(x - y) <= 1.6
                                                    and math.hypot(x - 8, y - 8) <= 6.6)),
    "paused": (GRAY, lambda x, y: 2 <= y <= 14 and 2 <= abs(x - 8) <= 5),
    "cannot": (AMBER, _sign),
    "stopped": (GRAY, _ring),
}
"""For each state its color, and whether a point belongs to its shape. The points are those of a
square whose side is 16, the size of the icon on a screen of 100 percent."""

FINE = 4
"""How many points stand for one place of a picture, along each side."""


@functools.lru_cache(maxsize=len(PICTURES))
def picture(state: str, side: int) -> bytes:
    """The picture of a state as a PNG file of `side` places along each side."""
    color, inside = PICTURES[state]
    at = [(point + 0.5) * 16 / (side * FINE) for point in range(side * FINE)]
    rows = bytearray()
    for row in range(side):
        rows.append(0)
        for column in range(side):
            covered = sum(inside(x, y) for y in at[row * FINE:(row + 1) * FINE]
                          for x in at[column * FINE:(column + 1) * FINE])
            rows += bytes((*color, 255 * covered // FINE ** 2))

    def part(kind: bytes, data: bytes) -> bytes:
        return (struct.pack(">I", len(data)) + kind + data
                + struct.pack(">I", zlib.crc32(kind + data)))
    # Eight bits for each of red, green, blue and how solid the place is.
    head = struct.pack(">IIBBBBB", side, side, 8, 6, 0, 0, 0)
    return (b"\x89PNG\r\n\x1a\n" + part(b"IHDR", head) + part(b"IDAT", zlib.compress(bytes(rows)))
            + part(b"IEND", b""))


# -- the texts -----------------------------------------------------------------------------------

def fitted(text: str, room: int) -> str:
    """`text` as it is where Windows has room for it, and otherwise cut at the end of a word.

    `room` counts as Windows counts, which takes a letter outside of Unicode's first plane for two.
    """
    width = room
    while True:
        short = textwrap.shorten(text, width, placeholder="\u2026", break_on_hyphens=False)
        if len(_as_windows(short)) <= 2 * room:
            return short
        width -= 1


def _as_windows(text: str) -> bytes:
    return text.encode("utf-16-le", "replace")


def write(field: ctypes.Array, text: str) -> None:
    """Put `text` into a field of a structure, cut where the field is too short for it. The field
    is all zeros before."""
    units = _as_windows(fitted(text, len(field) - 1))
    ctypes.memmove(field, units, len(units))


# -- the icon ------------------------------------------------------------------------------------

class Face:
    """The icon, and the window that belongs to it. Everything but `hear` runs in the thread that
    has made the window (`open`), because Windows gives its messages to no other."""

    def __init__(self, out: BinaryIO) -> None:
        self.out = out
        self.lines: queue.SimpleQueue[bytes | None] = queue.SimpleQueue()
        self.shown: dict | None = None
        """What the last line had it show. None before the first."""
        self.place: bool | None = None
        """Whether the icon is in the tray. None before it was tried."""
        self.drawn = 0
        """The size of the last picture, in places along each side."""
        self.words: list[dict] = []
        """The words of the system that wait to be said, of each title the newest."""
        self.menu: int | None = None
        """The menu that is open."""
        self.ending = False
        self.failed: Exception | None = None

    def open(self) -> None:
        """Make the window. Raises `OSError` where Windows gives none."""
        # -4 is DPI_AWARENESS_CONTEXT_PER_MONITOR_AWARE_V2. Without it Windows says that every
        # screen has 100 percent, and blows up what is drawn for that.
        function("user32", "SetProcessDpiAwarenessContext", c_int, c_void_p)(-4)
        self.taskbar_is_new = function("user32", "RegisterWindowMessageW", c_uint32, c_wchar_p)(
            "TaskbarCreated")
        # Windows keeps neither the procedure nor the name alive.
        self.procedure = PROCEDURE(self.receive)
        self.kind = WindowClass(procedure=ctypes.cast(self.procedure, c_void_p).value,
                                name=window_name())
        function("user32", "RegisterClassW", c_ushort, c_void_p)(byref(self.kind))
        self.window = function(
            "user32", "CreateWindowExW", c_void_p, c_uint32, c_wchar_p, c_wchar_p, c_uint32,
            c_int, c_int, c_int, c_int, c_void_p, c_void_p, c_void_p, c_void_p)(
                0, self.kind.name, self.kind.name, 0, 0, 0, 0, 0, None, None, None, None)
        if not self.window:
            raise OSError(last_error(), "Windows gave the icon no window")
        function("user32", "SetTimer", ctypes.c_size_t, c_void_p, ctypes.c_size_t, c_uint32,
                 c_void_p)(self.window, 1, LOOK_SECONDS * 1000, None)

    def run(self) -> None:
        """Receive the window's messages until the lines end or the window is closed. Raises what
        kept a line from being shown."""
        message = (ctypes.c_ubyte * 48)()       # MSG
        take = function("user32", "GetMessageW", c_int, c_void_p, c_void_p, c_uint32, c_uint32)
        pass_on = function("user32", "DispatchMessageW", ctypes.c_ssize_t, c_void_p)
        while take(message, None, 0, 0) > 0:
            pass_on(message)
        self.notify(REMOVE)
        if self.failed:
            raise self.failed

    def read(self, lines: BinaryIO) -> None:
        """Hand on every line, and at the end of them that they have ended. This is the work of a
        thread of its own."""
        try:
            for line in lines:
                self.hear(line)
        except OSError:
            pass        # the process at the other end was killed
        self.hear(None)

    def hear(self, line: bytes | None) -> None:
        self.lines.put(line)
        _post(self.window, LINES)

    def receive(self, window: int, message: int, first: int, second: int) -> int:
        """The answer to one message of the window. An error in here would be lost in Windows, so
        it is kept for `run`."""
        try:
            if message == LINES:
                self.catch_up()
            elif message == CLICKED:
                if second & 0xFFFF in OPENS:
                    self.clicked(first)
            elif message == self.taskbar_is_new:
                self.put()
            elif message in (TIMER, SCREEN):
                self.look()
                if message == TIMER:
                    self.say(idle=idle())
            elif message == CLOSE:
                self.end()
            else:
                return function("user32", "DefWindowProcW", ctypes.c_ssize_t, c_void_p, c_uint32,
                                ctypes.c_size_t, ctypes.c_ssize_t)(window, message, first, second)
        except Exception as error:
            self.failed = self.failed or error
            self.end()
        return 0

    def catch_up(self) -> None:
        """Do what the lines say that have come by now."""
        while not self.lines.empty():
            self.follow(self.lines.get())

    def follow(self, line: bytes | None) -> None:
        """Do what a line says. None is the end of the lines."""
        said = {} if line is None else json.loads(line)
        if line is None:
            self.end()
        if "show" in said:
            self.shown = said["show"]
            self.put()
        if "say" in said:
            word = said["say"]
            if self.shown is None:
                # Windows says a word beside an icon alone, and nobody has told the state yet.
                self.shown = {"state": "cannot", "menu": [[word["title"], "", []],
                                                          [word["text"], "", []]]}
                self.put()
            if word.get("keep"):
                self.words = [one for one in self.words if one["title"] != word["title"]] + [word]
                self.speak()
            elif not self.give(word):
                self.say(said=False)

    def end(self) -> None:
        """Have `run` return. An open menu goes first, because it takes the messages meanwhile."""
        self.ending = True
        if self.menu:
            function("user32", "EndMenu", c_int)()
        function("user32", "PostQuitMessage", None, c_int)(0)

    def say(self, **line: object) -> None:
        """Tell the process that started this one something, in a line of its own."""
        try:
            self.out.write(json.dumps(line).encode() + b"\n")
            self.out.flush()
        except OSError:
            self.end()      # nobody reads it any more

    # The tray

    def look(self) -> None:
        """Offer an icon again that has no place, and draw one anew that has the wrong size. Windows
        says when the display changes, but the taskbar can take its new scale after that. And give
        the words that wait."""
        if not self.place or self.drawn != self.side():
            self.put()
        self.speak()

    def put(self) -> None:
        """Have the tray show the state and the sentence of the last line, whether the icon is in
        it or not."""
        if self.shown is None:
            return
        self.drawn = self.side()
        icon, tip = self.icon(self.shown["state"], self.drawn), self.shown["menu"][0][0]
        there = self.notify(CHANGE, AS_SHOWN, icon, tip=tip)
        if not there and self.notify(ADD, AS_SHOWN, icon, tip=""):
            # It comes without a tip: a screen reader says the one that an icon came with for as
            # long as the icon is there, and after it the one that it has at the time.
            there = self.notify(CHANGE, AS_SHOWN, icon, tip=tip)
        # The taskbar has made a copy of its own.
        function("user32", "DestroyIcon", c_int, c_void_p)(icon)
        # Its clicks come in the form of version 4. An icon that is new begins with an older one.
        there = there and self.notify(TAKE_VERSION)
        if there != self.place:
            self.place = there
            self.say(place=there)
        self.speak()

    def give(self, word: dict) -> bool:
        """Have Windows say a word. Whether it does: it takes none while the icon has no place, and
        would lose one that comes while it shows none."""
        return shows_words() and self.notify(CHANGE, WITH_WORD, title=word["title"],
                                             info=word["text"])

    def speak(self) -> None:
        """Give the words that wait."""
        while self.words and self.give(self.words[0]):
            del self.words[0]

    def notify(self, what: int, flags: int = 0, icon: int | None = None, **texts: str) -> bool:
        """Tell the taskbar something of the icon. Whether it took it."""
        data = IconData(size=ctypes.sizeof(IconData), window=self.window, number=NUMBER,
                        flags=flags, message=CLICKED, icon=icon, version=4)
        for name, text in texts.items():
            write(getattr(data, name), text)
        return bool(function("shell32", "Shell_NotifyIconW", c_int, c_uint32, c_void_p)(
            what, byref(data)))

    def side(self) -> int:
        """The size of a small icon on the taskbar's screen, in places along each side."""
        taskbar = function("user32", "FindWindowW", c_void_p, c_wchar_p, c_wchar_p)(
            "Shell_TrayWnd", None)
        scale = function("user32", "GetDpiForWindow", c_uint32, c_void_p)(taskbar) or 96
        # 49 is SM_CXSMICON.
        return function("user32", "GetSystemMetricsForDpi", c_int, c_int, c_uint32)(49, scale)

    def icon(self, state: str, side: int) -> int:
        """The icon for a state in this size."""
        drawn, (result, *kinds) = picture(state, side), MAKE_ICON
        # An icon and no pointer, in the one version of the form that there is.
        return function("user32", "CreateIconFromResourceEx", result, *kinds)(
            drawn, len(drawn), 1, 0x00030000, side, side, 0)

    # The menu

    def clicked(self, place: int) -> None:
        """Open the menu where the icon is, and tell what was chosen once it is closed. The window
        gets its messages meanwhile, a second click among them."""
        if self.menu:
            return
        self.ask()
        if self.ending:
            return
        keys: list[str] = []
        self.menu = self.build(self.shown["menu"], keys)
        # Windows closes a menu at a click elsewhere only where its window has the keyboard.
        function("user32", "SetForegroundWindow", c_int, c_void_p)(self.window)
        # TPM_RETURNCMD, and TPM_RIGHTBUTTON, with which the right button chooses as well. The
        # place has x in its lower and y in its upper half, each with a sign.
        chosen = function("user32", "TrackPopupMenu", c_int, c_void_p, c_uint32, c_int, c_int,
                          c_int, c_void_p, c_void_p)(
            self.menu, 0x0100 | 0x0002, c_short(place).value, c_short(place >> 16).value, 0,
            self.window, None)
        function("user32", "DestroyMenu", c_int, c_void_p)(self.menu)
        self.menu = None
        key = keys[chosen - 1] if chosen else None
        if key in PAGES:
            # ASFW_ANY: the browser may come to the front. The task bar would take that from it.
            function("user32", "AllowSetForegroundWindow", c_int, c_uint32)(0xFFFFFFFF)
        elif function("user32", "GetForegroundWindow", c_void_p)() == self.window:
            self.notify(TAKE_KEYBOARD)
        if key is not None:
            self.say(chosen=key)

    def ask(self) -> None:
        """Say that the menu is about to be seen, and wait for the answer, which is the next
        `show`."""
        self.catch_up()
        self.say(chosen="open")
        before, until = self.shown, time.monotonic() + OPEN_SECONDS
        while self.shown is before:
            try:
                self.follow(self.lines.get(timeout=max(0.0, until - time.monotonic())))
            except queue.Empty:
                return

    def build(self, items: list, keys: list[str]) -> int:
        """A menu of the system with these items and the menus below them. The key of each that can
        be chosen is added to `keys`, and Windows tells it by its place there, from 1 on."""
        made = function("user32", "CreatePopupMenu", c_void_p)()

        def add(kind: int, number: int = 0, text: str | None = None) -> None:
            function("user32", "AppendMenuW", c_int, c_void_p, c_uint32, ctypes.c_size_t,
                     c_wchar_p)(made, kind, number, text and text.replace("&", "&&"))
        for text, key, below in items:
            if not text:
                add(0x0800)                                     # MF_SEPARATOR
            elif below:
                add(0x0010, self.build(below, keys), text)      # MF_POPUP
            elif key:
                keys.append(key)
                add(0, len(keys), text)
            else:
                for line in textwrap.wrap(text, WIDE):
                    add(0x0001, 0, line)                        # MF_GRAYED
        return made


USAGE = """\
usage: python -m jobos.client.icon_windows
It shows JobOS's icon in the tray of Windows for `jobos client icon run`, which starts it with a
pipe at its standard input and one at its standard output."""


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    if argv or not WINDOWS or sys.stdin is None or sys.stdout is None:
        print(USAGE, file=sys.stderr)
        return 2
    take_name()
    face = Face(sys.stdout.buffer)
    face.open()
    threading.Thread(target=face.read, args=(sys.stdin.buffer,), daemon=True).start()
    face.run()
    return 0


if __name__ == "__main__":
    code = 1
    try:
        code = main()
    except Exception:
        sys.excepthook(*sys.exc_info())
    # No shutdown of the interpreter: a thread may still be reading the standard input.
    os._exit(code)
