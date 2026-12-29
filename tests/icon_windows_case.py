"""Windows as the face of the icon meets it, for the tests on every system: a taskbar with its
tray and the queue of a window. Beside it the other side of the pipe, which is `icon.py` in the
product.

`Desktop` takes the place of `function` in `jobos.client.icon_windows`. It answers each call into
the system by a method of the same name, and takes only what the types that were declared for the
call take.
"""

import ctypes
import json
import queue
import struct
import unittest
import zlib
from unittest import mock

from jobos.client import icon_windows as W

WINDOW = 0x5150
TASKBAR = 0xBA5
RECORDS = "JobOS records the screen and the sound."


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


class Desktop:
    """A login session on Windows. `taskbar` is whether Explorer runs, and `scale` the dots per inch
    of the screen that has the taskbar."""

    def __init__(self):
        self.taskbar, self.scale, self.window = True, 96, None
        self.calls, self.handles, self.tray, self.said = [], {}, {}, []
        self.messages, self.handled = queue.Queue(), None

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
        getattr(self, ("add", "change", "remove", "give_back", "take")[what])(icon, there)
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
        if icon.flags & 0x10:
            self.said.append((text(icon.title), text(icon.info), there.picture))

    def remove(self, icon, _):
        del self.tray[icon.number]

    def take(self, icon, there):
        there.version = icon.version

    def explorer_ends(self):
        self.taskbar, self.tray = False, {}

    def explorer_starts(self, scale=96):
        """What every window at the top is told once the new taskbar is there."""
        self.taskbar, self.scale = True, scale
        self.tell(0xC0DE)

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
        self.desktop = Desktop()
        for change in (mock.patch.object(W, "function", self.desktop),
                       mock.patch.object(W, "WINDOWS", True),
                       mock.patch.dict("os.environ")):
            change.start()
            self.addCleanup(change.stop)
        W.os.environ.pop("JOBOS_HOME", None)
        self.pipe = Pipe()

    def face(self, answer=None):
        """A face whose window is there. Nothing is in the tray before the first line."""
        self.pipe, self.ended = Pipe(answer), False
        self.pipe.face = W.Face(self.pipe)
        self.pipe.face.open()
        return self.pipe.face

    def lines(self, *lines):
        """Hand lines to the face, as the thread that reads them does, and let it work."""
        for line in lines:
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
