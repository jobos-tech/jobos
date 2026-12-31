"""An X server that draws nothing, for the tests of what JobOS asks of one, and a session bus with
the shell of a desktop on it (`Bus`). A test can say what is to be seen on its display (`Shows`),
and ffmpeg reads that as from any other.

The server speaks the protocol to the real `libxcb`, on a loopback port, and answers from what a
test has put into it. So the tests need no display, and they see what becomes of an answer, of an
error and of a server that goes away.
"""

import contextlib
import ctypes
import itertools
import os
import socket
import struct
import sys
import threading
import unittest
from dataclasses import dataclass, field

ROOT = 0x100
WM_CLASS = 67
SHAPES = 129
"""The number of the requests about shapes."""
SCREENS = 140
"""The number of the requests about the screens that show the display (RandR)."""
COUNTERS = 134
"""The number of the requests about counters (SYNC)."""
REFUSED = 150
"""The number of the requests of the extensions that ffmpeg takes for granted. The server refuses
each of them, and ffmpeg then reads the pictures without shared memory and draws no mouse."""


def there() -> bool:
    try:
        return sys.platform == "linux" and bool(ctypes.CDLL("libxcb.so.1"))
    except OSError:
        return False


needs_xcb = unittest.skipUnless(there(), "needs libxcb, with which JobOS asks the X server")


def padded(data, step=4):
    return data + bytes(-len(data) % step)


@contextlib.contextmanager
def nobody():
    """The name of a display on which no server answers. The server of another test, which can run
    at the same time, does not come up there either."""
    with socket.socket() as held:
        held.bind(("127.0.0.1", 0))
        yield f"127.0.0.1:{held.getsockname()[1] - 6000}"


@dataclass
class Window:
    box: tuple = (0, 0, 100, 100)
    """Its place on the display."""
    holds: dict = field(default_factory=dict)
    """What it holds under each name: a text, bytes, numbers or names."""
    depth: int = 24
    drawn: bool = True
    popup: bool = False
    """One that no window manager puts a frame around, as a menu."""
    mouse_only: bool = False
    shape: tuple | None = None
    """The rectangles to which it is cut, each by its left and upper edge, its width and height."""
    within: int = ROOT


@dataclass
class Shows:
    """What is to be seen on a display, row by row, in the form that its server has pixels in: how
    many bits of a color there are (`depth`), in how many bits each pixel lies, and whether the
    highest of its bytes comes first."""
    rows: list[bytes]
    depth: int = 24
    bits: int = 32
    highest_first: bool = False


class Server:
    """`name` is what `DISPLAY` says of it, and `size` the display's width and height. `windows` has
    the windows by their numbers, from back to front. The number of each question that came is in
    `asked`. With `events` it says something that nobody asked for before each answer. `before` has
    the root windows of the screens before this one, where it has several. Without `shapes` it has
    no such extension. `monitors` has for each screen the part of the display that it shows and
    whether it is the main one. While it is None the server has not heard of them. `counters` has
    the values of its counters by their names, and is None on a server that has none. It names them
    to nobody who has not said before which version of those requests they speak. `shows` is what
    the display shows, and is None on a server that nobody reads a picture from.

    A client that has asked for it hears of each window that comes up on the display and that goes
    (`add`, `hide`, `end`), behind every answer that it has got until then and before every one that
    it gets afterward."""

    def __init__(self, width=640, height=480):
        self.size, self.asked, self.lock = (width, height), [], threading.Lock()
        self.windows, self.holds, self.numbers = {}, {}, itertools.count(0x200000)
        self.atoms, self.events, self.before = {"WM_CLASS": WM_CLASS}, False, ()
        self.shapes, self.monitors, self.counters, self.version = True, None, None, None
        self.shows: Shows | None = None
        self.hearing: dict[socket.socket, int] = {}     # and the last request of each
        self.listening = socket.socket()
        for number in itertools.count(100):
            try:
                self.listening.bind(("127.0.0.1", 6000 + number))
                break
            except OSError:
                pass            # another test's, or a program's
        self.name = f"127.0.0.1:{number}"
        self.listening.listen()
        self.clients = []
        self.threads = [threading.Thread(target=self.accept, daemon=True)]
        self.threads[0].start()

    def close(self):
        """Go away, as at the end of a login."""
        for one in (self.listening, *self.clients):
            try:
                one.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            one.close()
        for thread in self.threads:
            thread.join(20)

    def left(self) -> bool:
        """Whether every client has closed its connection. Each gets some seconds for it."""
        clients = self.threads[1:]
        for thread in clients:
            thread.join(5)
        return bool(clients) and not any(thread.is_alive() for thread in clients)

    # What a test puts into it.

    def add(self, *words, **known) -> int:
        """A window in front of all others, with these words as its class. Returns its number."""
        window, number = Window(**known), next(self.numbers)
        if words:
            window.holds = {"WM_CLASS": "".join(f"{word}\0" for word in words), **window.holds}
        with self.lock:
            self.windows[number] = window
            if window.drawn and window.within == ROOT:
                self.say(16, number, struct.pack("<hhHHHB", *window.box, 0, window.popup))
                self.say(19, number, bytes([window.popup]))
        return number

    def hide(self, number):
        """Take a window off the display. Its program keeps it."""
        with self.lock:
            self.windows[number].drawn = False
            self.say(18, number)

    def end(self, number):
        """Take a window off the display for good. From then on every question about it is
        refused."""
        self.hide(number)
        with self.lock:
            del self.windows[number]
            self.say(17, number)

    def say(self, event, number, more=b""):
        """Tell of a window: CreateNotify is 16, DestroyNotify 17, UnmapNotify 18, MapNotify 19."""
        for client, sequence in self.hearing.items():
            client.sendall(struct.pack("<BxHII20s", event, sequence, ROOT, number, more))

    def manage(self, *windows, name="Xfwm4", **holds) -> int:
        """Have a window manager of this name with these windows, from back to front. Returns the
        number of its own window."""
        own = next(self.numbers)
        self.windows = {own: Window((-1000, -1000, 5, 5), {
            "WM_CLASS": "xfwm4\0Xfwm4\0", "_NET_WM_NAME": name,
            "_NET_SUPPORTING_WM_CHECK": (own,)}, popup=True), **self.windows}
        self.holds |= {"_NET_SUPPORTING_WM_CHECK": (own,), "_NET_CLIENT_LIST_STACKING": windows,
                       "_NET_CURRENT_DESKTOP": (0,), "_NET_ACTIVE_WINDOW": (0,), **holds}
        return own

    # The protocol.

    def accept(self):
        while True:
            try:
                client, _ = self.listening.accept()
            except OSError:
                return
            # Each answer is a packet of its own, and none waits until the one before has arrived.
            client.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
            self.clients.append(client)
            thread = threading.Thread(target=self.serve, args=(client,), daemon=True)
            self.threads.append(thread)
            thread.start()

    def serve(self, client):
        def read(count):
            data = b""
            while len(data) < count:
                more = client.recv(count - len(data))
                if not more:
                    raise ConnectionError
                data += more
            return data
        try:
            _order, _major, _minor, name, key = struct.unpack("<BxHHHHxx", read(12))
            read(len(padded(bytes(name))) + len(padded(bytes(key))))
            client.sendall(self.welcome())
            for sequence in itertools.count(1):
                kind, detail, length = struct.unpack("<BBH", read(4))
                body = read(4 * length - 4)
                with self.lock:
                    self.asked.append(kind)
                    # ChangeWindowAttributes: SubstructureNotify of the root window. No answer.
                    if (kind, body) == (2, struct.pack("<III", ROOT, 0x800, 0x80000)):
                        self.hearing[client] = sequence
                        continue
                    if client in self.hearing:
                        self.hearing[client] = sequence
                    answer = self.answer(kind, detail, body)
                    if self.events:
                        client.sendall(struct.pack("<BxH28x", 34, sequence))    # MappingNotify
                    if isinstance(answer, int):         # the number of an error
                        client.sendall(struct.pack("<BBHIHB21x", 0, answer, sequence, 0, 0, kind))
                    else:
                        extra, head, rest = answer
                        rest = padded(rest)
                        client.sendall(struct.pack("<BBHI", 1, extra, sequence, len(rest) // 4)
                                       + head.ljust(24, b"\0") + rest)
        except OSError:
            pass
        finally:
            with self.lock:
                self.hearing.pop(client, None)

    def welcome(self):
        (width, height), shows = self.size, self.shows
        screens = [struct.pack("<IIIIIHHHHHHIBBBB", root, 1, 0xffffff, 0, 0, width, height, 300,
                               200, 1, 1, 0x21, 0, 0, shows.depth if shows else 24, 0)
                   for root in (*self.before, ROOT)]
        # The depths of which the server says how their pixels lie. Its own is behind another one.
        forms = [struct.pack("<BBB5x", *one) for one in (
            ((1, 1, 32), (shows.depth, shows.bits, 32)) if shows else ())]
        # Each window that a client makes would have a number from the second of these on.
        rest = struct.pack("<IIIIHHBBBBBBBB4x", 1, 0x200000, 0x1fffff, 0, 0, 65535, len(screens),
                           len(forms), bool(shows and shows.highest_first), 0, 32, 32, 8,
                           255) + b"".join(forms + screens)
        return struct.pack("<BxHHH", 1, 11, 0, len(rest) // 4) + rest

    def answer(self, kind, detail, body):
        """The answer to a question: a byte, 24 bytes at the most, and what comes behind them. Or
        the number of an error."""
        if kind == 16:                                                              # InternAtom
            [length] = struct.unpack_from("<H", body)
            return 0, struct.pack("<I", self.atom(body[4:4 + length].decode())), b""
        if kind == 98:                                                          # QueryExtension
            there = {b"SHAPE": self.shapes and SHAPES,
                     b"MIT-S": self.shows and REFUSED, b"XFIXE": self.shows and REFUSED,
                     b"RANDR": self.monitors is not None and SCREENS,
                     b"SYNC": self.counters is not None and COUNTERS}.get(body[4:9]) or 0
            return 0, struct.pack("<BB", there > 0, there), b""
        if kind == SCREENS and self.monitors is not None:
            if detail != 42 or body != struct.pack("<II", ROOT, 1):
                return 1
            # Each with its name, its outputs and its size in millimeters. The first has two.
            return 0, struct.pack("<III", 0, len(self.monitors), 1 + len(self.monitors)), b"".join(
                struct.pack("<IBBHhhHHII", 0x141, main, 1, 1 + (not at), *box, 300, 200)
                + struct.pack("<II", 0x42, 0x43)[at > 0 and 4:]
                for at, (box, main) in enumerate(self.monitors))
        if kind == COUNTERS and self.counters is not None:
            named = dict(enumerate(self.counters, 0x51))
            if detail == 0 and len(body) == 4:                                          # Initialize
                self.version = tuple(body[:2])
                return 0, bytes([3, 1]), b""
            if self.version != (3, 1):
                return 1
            if detail == 1 and not body:                                        # ListSystemCounters
                return 0, struct.pack("<I", len(named)), b"".join(
                    padded(struct.pack("<IiIH", number, 0, 4, len(name)) + name.encode())
                    for number, name in named.items())
            if detail == 5 and struct.unpack("<I", body)[0] in named:                 # QueryCounter
                value = self.counters[named[struct.unpack("<I", body)[0]]]
                return 0, struct.pack("<iI", value >> 32, value & 0xFFFFFFFF), b""
            return 2                                                                      # BadValue
        if kind == 73 and self.shows:                                                   # GetImage
            left, top, width, height = struct.unpack_from("<4xhhHH", body)
            each = self.shows.bits // 8
            return self.shows.depth, struct.pack("<I", 0x21), b"".join(
                padded(row[left * each:(left + width) * each])
                for row in self.shows.rows[top:top + height])
        if kind not in (3, 14, 15, 20, 40, SHAPES if self.shapes else 3):
            return 1                                                                # BadRequest
        [number] = struct.unpack_from("<I", body)
        window = self.windows.get(number)
        if number == ROOT:
            window = Window((0, 0, *self.size), self.holds,
                            depth=self.shows.depth if self.shows else 24)
        if window is None:
            return 9 if kind == 14 else 3                               # BadDrawable, BadWindow
        left, top, width, height = window.box
        if kind == 3:                                                   # GetWindowAttributes
            state = 2 * window.drawn
            around = self.windows.get(window.within)
            if window.drawn and around and not around.drawn:
                state = 1
            return 0, struct.pack("<IHBBIIBBBBI", 0, 1 + window.mouse_only, 0, 0, 0, 0, 0, 0, state,
                                  window.popup, 0), bytes(12)
        if kind == 14:                                                              # GetGeometry
            around = self.windows.get(window.within, Window()).box
            return window.depth, struct.pack("<IhhHHH", ROOT, left - around[0], top - around[1],
                                             width, height, 0), b""
        if kind == 15:                                                              # QueryTree
            within = [one for one, other in self.windows.items() if other.within == number]
            return 0, struct.pack("<IIH", ROOT, window.within, len(within)), \
                struct.pack(f"<{len(within)}I", *within)
        if kind == SHAPES:                                                  # ShapeGetRectangles
            shape = ((0, 0, width, height),) if window.shape is None else window.shape
            return 0, struct.pack("<I", len(shape)), b"".join(
                struct.pack("<hhHH", *piece) for piece in shape)
        if kind == 40:                                                      # TranslateCoordinates
            return 1, struct.pack("<Ihh", 0, left, top), b""
        _number, name, _type, offset, length = struct.unpack("<5I", body)           # GetProperty
        names = {number: name for name, number in self.atoms.items()}
        value = window.holds.get(names[name])
        if value is None:
            return 0, bytes(12), b""
        if isinstance(value, str):
            value = value.encode()
        form = 8 if isinstance(value, bytes) else 32
        if form == 32:
            value = struct.pack(f"<{len(value)}I", *(
                self.atom(one) if isinstance(one, str) else one for one in value))
        held = value[4 * offset:4 * (offset + length)]
        return form, struct.pack("<III", 1, len(value) - len(held), len(held) // (form // 8)), held

    def atom(self, name):
        return self.atoms.setdefault(name, 300 + len(self.atoms))


class Bus:
    """`address` is what a login says of it. `says` has the properties of the shell by their names,
    or the settings of a program of Xfce, each a truth value or a text; one that is missing there is
    refused. Each question is in `asked`: whom it is for, the path, and what is asked for. While it
    is `silent`, nobody gets an answer. With `leaves` it ends the connection at a question.

    `windows` is what JobOS's extension of GNOME's shell gives (`gnome_shell`), a text, or an
    `Exception` whose text it answers as an error. Without it nobody has such an object. The one of
    an `older` JobOS refuses a question in which windows are named.

    It takes only what is in the form of the protocol, and closes the connection otherwise, as a
    real one does."""

    ORDER = b"l" if sys.byteorder == "little" else b"B"

    def __init__(self):
        self.says, self.asked, self.clients = {}, [], []
        self.silent = self.leaves = self.older = False
        self.windows = OSError("No such object")
        self.listening = socket.socket(socket.AF_UNIX)
        self.listening.bind("")             # The system gives it a name, and there is no file.
        self.address = f"unix:abstract={self.listening.getsockname()[1:].decode()},guid=0"
        self.listening.listen()
        self.threads = [threading.Thread(target=self.accept, daemon=True)]
        self.threads[0].start()

    close, left = Server.close, Server.left

    def accept(self):
        while True:
            try:
                client, _ = self.listening.accept()
            except OSError:
                return
            self.clients.append(client)
            thread = threading.Thread(target=self.serve, args=(client,), daemon=True)
            self.threads.append(thread)
            thread.start()

    def serve(self, client):
        stream, last = client.makefile("rb"), 0
        try:
            who = str(os.getuid()).encode().hex()
            right = stream.readline() == f"\0AUTH EXTERNAL {who}\r\n".encode()
            client.sendall(b"OK 0123456789abcdef0123456789abcdef\r\n" if right else
                           b"REJECTED EXTERNAL\r\n")
            if stream.readline() != b"BEGIN\r\n" or not right:
                raise ConnectionError
            while True:
                serial, fields, words = self.call(stream)
                if serial <= last or (fields[3] == "Hello") != (last == 0):
                    raise ConnectionError
                last = serial
                if fields[3] == "Hello":
                    # The bus gives the client a name, and tells it so in a message of its own.
                    client.sendall(self.message(2, serial, b"s", self.held(":1.5"))
                                   + self.message(4, 0, b"s", self.held(":1.5")))
                    continue
                question = fields[2], fields[3], fields.get(8, "")
                listed = question in (("tech.jobos.Windows1", "List", ""),
                                      ("tech.jobos.Windows1", "Look", "s"))
                if not listed and question not in (
                        ("org.freedesktop.DBus.Properties", "Get", "ss"),
                        ("org.xfce.Xfconf", "GetProperty", "ss")):
                    raise ConnectionError
                self.asked.append((fields[6], fields[1], *words))
                if self.leaves:
                    raise ConnectionError
                if listed:
                    said = (OSError(f"No such method “{fields[3]}”") if self.older and words
                            else self.windows)
                    if not self.silent:
                        client.sendall(self.message(3 if isinstance(said, Exception) else 2,
                                                    serial, b"s", self.held(str(said))))
                    continue
                has, kind, form = self.says.get(words[1]), 2, b"v"
                if has is None:
                    kind, form, body = 3, b"s", self.held("error 48: nobody has it")
                elif isinstance(has, str):
                    body = b"\x01s\0\0" + self.held(has)
                else:
                    body = b"\x01b\0\0" + struct.pack("=I", has)
                if not self.silent:
                    client.sendall(self.message(kind, serial, form, body))
        except (OSError, LookupError, struct.error):
            client.close()

    @staticmethod
    def held(text):
        return struct.pack("=I", len(text.encode())) + text.encode() + b"\0"

    def message(self, kind, answers, signature, body):
        """A message of the bus: 2 for what a call returns, 3 for an error, 4 for a signal."""
        fields = b"\x05\x01u\0" + struct.pack("=I", answers) if answers else b""
        fields += b"\x08\x01g\0\x01" + signature + b"\0"
        return struct.pack("=cBBBIII", self.ORDER, kind, 1, 1, len(body), 7, len(fields)) \
            + padded(fields, 8) + body

    def call(self, stream):
        """The next call of a client: its number, its fields by theirs, and its arguments, which
        are texts."""
        def text(data, at):
            [length] = struct.unpack_from("=I", data, at)
            if data[at + 4 + length] != 0:
                raise ConnectionError
            return data[at + 4:at + 4 + length].decode(), at + 5 + length
        head = stream.read(16)
        order, kind, _flags, version, length, serial, size = struct.unpack("=cBBBIII", head)
        if (order, kind, version) != (self.ORDER, 1, 1) or not serial:
            raise ConnectionError
        data, body, fields, words, at = stream.read(size), b"", {}, [], 0
        if any(stream.read(-size % 8)):
            raise ConnectionError
        while at < size:
            at += -at % 8
            code, form, at = data[at], data[at + 1:at + 4], at + 4
            if form == b"\x01g\0":
                fields[code], at = data[at + 1:at + 1 + data[at]].decode(), at + 2 + data[at]
            elif form == (b"\x01o\0" if code == 1 else b"\x01s\0"):
                fields[code], at = text(data, at)
            else:
                raise ConnectionError
        body, at = stream.read(length), 0
        while at < length:
            word, at = text(body, at + -at % 4)
            words.append(word)
        if fields.get(8, "") != "s" * len(words):
            raise ConnectionError
        return serial, fields, words
