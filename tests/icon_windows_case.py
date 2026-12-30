"""Windows as the face of the icon meets it, for the tests on every system: a taskbar with its
tray, the queue of a window, and a menu with a person at it. Beside it the other side of the pipe,
which is `icon.py` in the product.

`Desktop` takes the place of `function` in `jobos.client.icon_windows`. It answers each call into
the system by a method of the same name, and takes only what the types that were declared for the
call take.
"""

import ctypes
import json
import queue
import re
import struct
import tempfile
import unittest
import zlib
from pathlib import Path
from unittest import mock

from jobos.client import icon_windows as W
from tests.test_autostart import Registry

WINDOW = 0x5150
TASKBAR = 0xBA5
OTHER = 0xE1E
"""The window of the program that the person works with."""

RECORDS = "JobOS records the screen and the sound."

LINE = "-" * 9
"""How `Desktop` gives the line between two groups of a menu."""

MENU = [
    [RECORDS, "", []],
    ["", "", []],
    ["Pause", "", [["For 5 minutes", "pause 300", []], ["For an hour", "pause 3600", []],
                   ["Until I resume", "pause", []]]],
    ["Leave out Firefox from now on", "leave-out firefox", []],
    ["What is left out", "", [
        ["Record Signal again", "record signal", []],
        ["1Password, KeePassXC and 10 more, which JobOS brings", "", []],
        ["", "", []],
        ["The sound goes on.", "", []]]],
    ["Delete the last minutes", "", [
        ["Whole recordings go. It cannot be undone.", "", []],
        ["Delete the last 5 minutes", "delete 5m", []]]],
    ["", "", []],
    ["Open the page of today", "page", []]]
"""A menu with an item of each kind."""


def show(state="recording", *menu):
    """The line that has the face show `state`. `menu` begins with its sentence."""
    return {"show": {"state": state, "menu": [list(item) for item in menu or [[RECORDS, "", []]]]}}


def text(field) -> str:
    """What a field for text holds, up to its end."""
    return bytes(field).decode("utf-16-le").partition("\0")[0]


def pixels(picture: bytes) -> list[list[tuple[int, int, int, int]]]:
    """The rows of a picture as PNG, each place as red, green, blue and how solid it is."""
    assert picture[:8] == b"\x89PNG\r\n\x1a\n", picture[:8]
    at, parts = 8, {}
    while at < len(picture):
        size, kind = struct.unpack(">I4s", picture[at:at + 8])
        data, check = picture[at + 8:at + 8 + size], picture[at + 8 + size:at + 12 + size]
        assert check == struct.pack(">I", zlib.crc32(kind + data))
        parts[kind], at = data, at + 12 + size
    width, height, *form = struct.unpack(">IIBBBBB", parts[b"IHDR"])
    assert form == [8, 6, 0, 0, 0], form
    raw, stride = zlib.decompress(parts[b"IDAT"]), 1 + 4 * width
    assert len(raw) == stride * height and not any(raw[::stride])
    rows = [raw[at + 1:at + stride] for at in range(0, len(raw), stride)]
    return [[tuple(row[x:x + 4]) for x in range(0, len(row), 4)] for row in rows]


def choices(items, above=()):
    """What can be chosen in a menu: for each the texts on the way to it, and its key."""
    for words, key, below in items:
        yield from [((*above, words), key)] if key else choices(below, (*above, words))


class Desktop:
    """A login session on Windows. `taskbar` is whether Explorer runs, and `scale` the dots per inch
    of the screen that has the taskbar.

    `person` is called while a menu is open. It returns the item that is chosen, by its text and
    those of the menus before it, or None where the menu is closed by Escape. `front` is the window
    that has the keyboard."""

    def __init__(self):
        self.taskbar, self.scale, self.window = True, 96, None
        self.calls, self.handles, self.tray, self.said = [], {}, {}, []
        self.messages, self.handled = queue.Queue(), None
        self.front, self.menus, self.seen, self.opened = OTHER, {}, None, []
        self.person = lambda: None
        self.identifier, self.ticks, self.last_key = None, 5_000_000, 5_000_000
        self.shows = 5      # QUNS_ACCEPTS_NOTIFICATIONS

    def __call__(self, library, name, result, *kinds):
        method = getattr(self, name)

        def call(*given):
            assert len(given) == len(kinds), (name, given)
            for kind, value in zip(kinds, given):
                kind.from_param(value)
            self.calls.append((name, given))
            return method(*given)
        return call

    def called(self, name):
        return [given for called, given in self.calls if called == name]

    def SetCurrentProcessExplicitAppUserModelID(self, name):
        assert self.window is None, "Windows asks for it before the program has a window"
        assert " " not in name and len(name) <= 128, name
        self.identifier = name
        return 0

    # The last key. Both numbers are of 32 bits, and begin anew after 49 days.

    def GetLastInputInfo(self, info):
        assert info[0] == ctypes.sizeof(info) == 8
        if self.last_key is None:
            return 0
        info[1] = self.last_key % (1 << 32)
        return 1

    def GetTickCount(self):
        return self.ticks % (1 << 32)

    # The window and its messages.

    def SetProcessDpiAwarenessContext(self, kind):
        assert self.window is None, "it counts only for windows that are made afterward"
        return 1

    def RegisterWindowMessageW(self, name):
        return {"TaskbarCreated": 0xC0DE}[name]

    def RegisterClassW(self, kind):
        self.kind = kind._obj
        return 1

    def CreateWindowExW(self, more, kind, name, style, left, top, width, height, parent, menu,
                        instance, data):
        assert kind == self.kind.name and not style, "a window that nobody sees"
        assert parent is None, "a window of messages alone is not told of a new taskbar"
        self.window = WINDOW
        self.receive = W.PROCEDURE(self.kind.procedure)
        return WINDOW

    def DefWindowProcW(self, window, message, first, second):
        return 0

    def SetTimer(self, window, number, milliseconds, procedure):
        self.timer = milliseconds
        return number

    def PostMessageW(self, window, message, first, second):
        self.messages.put((window, message, first, second))
        return 1

    def PostQuitMessage(self, code):
        self.messages.put(None)

    def GetMessageW(self, buffer, window, first, last):
        self.handled = self.messages.get(timeout=20)
        return 0 if self.handled is None else 1

    def DispatchMessageW(self, buffer):
        return self.receive(*self.handled)

    def tell(self, message, first=0, second=0):
        """A message to the window, by the system."""
        self.messages.put((WINDOW, message, first, second))

    # The menu. One is a list of its items: the text, the number, and the items of the menu below.

    def CreatePopupMenu(self):
        handle = 0x3E0 + len(self.called("CreatePopupMenu"))
        self.menus[handle] = []
        return handle

    def AppendMenuW(self, menu, flags, number, words):
        assert flags or number, "0 is what the menu returns where nothing was chosen"
        # Windows shows an ampersand only where two stand together.
        words = words and re.sub("&(.)", r"\1", words)
        kinds = {0x800: (LINE, None, []),                               # MF_SEPARATOR
                 0x10: (words, None, self.menus.get(number)),           # MF_POPUP
                 1: (words, None, []), 0: (words, number, [])}          # MF_GRAYED, MF_STRING
        if flags == 0x10:
            del self.menus[number]      # it belongs to the menu above it from now on
        self.menus[menu].append(kinds[flags])
        return 1

    def SetForegroundWindow(self, window):
        self.front = window
        return 1

    def GetForegroundWindow(self):
        return self.front

    def AllowSetForegroundWindow(self, process):
        assert self.front == WINDOW, "Windows takes this from the process in front alone"
        return 1

    def TrackPopupMenu(self, menu, flags, x, y, reserved, window, rectangle):
        """It returns when the menu is closed, and handles the messages of its thread meanwhile."""
        assert flags & 0x100, "without TPM_RETURNCMD the choice comes as a message of its own"
        assert flags & 2, "without TPM_RIGHTBUTTON the right button chooses nothing"
        assert self.front == WINDOW, "a click elsewhere would not close the menu"
        assert self.seen is None, "one menu is open already"
        self.opened.append((x, y))
        self.seen = self.menus[menu]
        chosen, items = self.person(), self.seen
        self.seen = None
        if chosen is None or items is None:
            return 0
        *above, last = chosen
        for name in above:
            (items,) = [below for text, _, below in items if text == name and below]
        (number,) = [number for text, number, _ in items if text == last and number]
        return number

    def EndMenu(self):
        self.seen = None
        return 1

    def DestroyMenu(self, menu):
        del self.menus[menu]
        return 1

    def handle_messages(self):
        """What an open menu does with the messages that wait. The end of the program is no message
        for a window, and stays for the loop behind the menu."""
        ends = False
        while not self.messages.empty():
            message = self.messages.get()
            if message is None:
                ends = True
            else:
                self.receive(*message)
        if ends:
            self.messages.put(None)

    def texts(self, items=None):
        """The open menu as a person reads it: a text for each item, and a list with the text and
        the items below it for one that opens a menu."""
        return [[words, *self.texts(below)] if below else words
                for words, _, below in (self.seen if items is None else items)]

    # The taskbar.

    def FindWindowW(self, kind, name):
        assert name is None
        found = {W.window_name(): self.window, "Shell_TrayWnd": self.taskbar and TASKBAR}
        return found.get(kind) or None

    def GetDpiForWindow(self, window):
        return self.scale if window == TASKBAR else 0

    def GetSystemMetricsForDpi(self, number, dpi):
        assert number == 49, "the width of a small icon"
        assert dpi >= 96, "Windows has no scale below 100 percent"
        return dpi // 6

    def CreateIconFromResourceEx(self, picture, size, icon, version, width, height, flags):
        assert (icon, version) == (1, 0x00030000) and size == len(picture)
        handle = 0x1C0 + len(self.called("CreateIconFromResourceEx"))
        self.handles[handle] = pixels(picture)
        assert len(self.handles[handle]) == width == height
        return handle

    def DestroyIcon(self, handle):
        del self.handles[handle]        # what is in the tray is a copy
        return 1

    def Shell_NotifyIconW(self, what, icon):
        icon = W.IconData.from_buffer_copy(icon._obj)
        assert (icon.size, icon.window) == (ctypes.sizeof(W.IconData), WINDOW)
        there = self.tray.get(icon.number)
        if not self.taskbar or (there is None) != (what == 0):
            return 0
        getattr(self, ("add", "change", "remove", "take_keyboard", "take")[what])(icon, there)
        return 1

    def add(self, icon, _):
        self.tray[icon.number] = W.IconData()       # it has what the flags name, and no more
        self.change(icon, self.tray[icon.number])
        self.name = text(icon.tip)

    def change(self, icon, there):
        if icon.flags & 1:
            there.message = icon.message
        if icon.flags & 2:
            there.picture = self.handles[icon.icon]
        if icon.flags & 4:
            assert icon.flags & 0x80, "without NIF_SHOWTIP the icon has no tip in version 4"
            there.tip = icon.tip
        if icon.flags & 0x10 and self.shows == 5:       # it loses the others
            self.said.append((text(icon.title), text(icon.info)))

    def remove(self, icon, _):
        del self.tray[icon.number]

    def take_keyboard(self, icon, there):
        self.front = TASKBAR

    def take(self, icon, there):
        there.version = icon.version

    def explorer_ends(self):
        self.taskbar, self.tray = False, {}

    def explorer_starts(self, scale=96):
        """What every window at the top is told once the new taskbar is there."""
        self.taskbar, self.scale = True, scale
        self.tell(0xC0DE)

    def click(self, event=0x400, x=1455, y=932):
        """What the taskbar tells of the icon in the form of version 4."""
        ((number, icon),) = self.tray.items()
        self.tell(icon.message, (y & 0xFFFF) << 16 | x & 0xFFFF, number << 16 | event)

    def SHQueryUserNotificationState(self, state):
        state._obj.value = self.shows
        return 0 if self.shows else -1

    def heard(self):
        """What Windows gives a screen reader as the name of the icon: the tip that it came with,
        for as long as it is there, and after it the one that it has now."""
        return f"{self.name} {self.icon[1]}"

    @property
    def icon(self):
        """The one icon in the tray: its picture and its tip."""
        (icon,) = self.tray.values()
        assert icon.version == 4 and icon.message, "its clicks come in the form of version 4"
        return icon.picture, text(icon.tip)


class Pipe:
    """The standard output of the face. What is written there is read at once by `answer`, which
    is the other side: it gets each line, and what it returns goes to the face as a line."""

    def __init__(self, answer=None):
        self.said, self.face, self.gone = [], None, False
        self.answer = answer or (lambda line: None)

    def write(self, data):
        if self.gone:
            raise BrokenPipeError(32, "The pipe has been ended")
        assert data.endswith(b"\n") and data.count(b"\n") == 1, data
        self.said.append(json.loads(data))
        if (line := self.answer(self.said[-1])) is not None:
            self.face.lines.put(json.dumps(line).encode())

    def flush(self):
        pass

    def of(self, key):
        """What was said under one key, in order."""
        return [line[key] for line in self.said if key in line]


class WithDesktop(unittest.TestCase):
    """A face on a `Desktop`, whose steps the test takes one after the other."""

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.state = Path(directory.name) / "state"
        self.desktop, self.registry = Desktop(), Registry()
        for change in (mock.patch.object(W, "function", lambda *words: self.desktop(*words)),
                       mock.patch.object(W, "WINDOWS", True),
                       mock.patch.object(W.autostart, "_winreg", lambda: self.registry),
                       mock.patch.object(W.paths, "dirs", lambda: mock.Mock(state=self.state)),
                       mock.patch.dict("os.environ")):
            change.start()
            self.addCleanup(change.stop)
        W.os.environ.pop("JOBOS_HOME", None)
        self.pipe = Pipe()

    def again(self, line):
        """What the product answers to "open": how things stand, also where nothing is new."""
        return self.last if line == {"chosen": "open"} else None

    def face(self, answer=None):
        """A face whose window is there, each in a session of its own. Nothing is in the tray
        before the first line."""
        if self.desktop.window:
            self.desktop = Desktop()
        self.pipe, self.ended = Pipe(answer or self.again), False
        self.pipe.face = W.Face(self.pipe)
        self.pipe.face.open()
        return self.pipe.face

    def menu(self, does=lambda: None, menu=MENU, answer=None, state="recording"):
        """Have the face show `menu`, click on its icon, and do `does` while the menu is open.
        Returns the menu as the person read it."""
        read = []

        def person():
            read.append(self.desktop.texts())
            return does()
        self.face(answer)
        self.desktop.person = person
        self.lines(show(state, *menu))
        self.desktop.click()
        self.work()
        return read[0] if read else None

    def lines(self, *lines):
        """Hand lines to the face, as the thread that reads them does, and let it work."""
        for line in lines:
            self.last = line
            self.pipe.face.hear(json.dumps(line).encode())
        self.work()

    def work(self):
        """Have the face receive every message that waits."""
        while not (self.ended or self.desktop.messages.empty()):
            message = self.desktop.messages.get()
            if message is None:
                self.ended = True
            else:
                self.desktop.receive(*message)
        if self.pipe.face.failed:
            raise self.pipe.face.failed
