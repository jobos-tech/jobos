"""An X server that draws nothing, for the tests of what JobOS asks of one.

It speaks the protocol to the real `libxcb`, on a loopback port, and answers from what a test has
put into it. So the tests need no display, and they see what becomes of an answer, of an error and
of a server that goes away.
"""

import contextlib
import ctypes
import itertools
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


def there() -> bool:
    try:
        return sys.platform == "linux" and bool(ctypes.CDLL("libxcb.so.1"))
    except OSError:
        return False


needs_xcb = unittest.skipUnless(there(), "needs libxcb, with which JobOS asks the X server")


def padded(data):
    return data + bytes(-len(data) % 4)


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


class Server:
    """`name` is what `DISPLAY` says of it, and `size` the display's width and height. `windows` has
    the windows by their numbers, from back to front. The number of each question that came is in
    `asked`. With `events` it says something that nobody asked for before each answer. `before` has
    the root windows of the screens before this one, where it has several. Without `shapes` it has
    no such extension."""

    def __init__(self, width=640, height=480):
        self.size, self.asked, self.lock = (width, height), [], threading.Lock()
        self.windows, self.holds, self.numbers = {}, {}, itertools.count(0x200000)
        self.atoms, self.events, self.before = {"WM_CLASS": WM_CLASS}, False, ()
        self.shapes = True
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
        self.windows[number] = window
        return number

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

    def welcome(self):
        width, height = self.size
        screens = [struct.pack("<IIIIIHHHHHHIBBBB", root, 1, 0xffffff, 0, 0, width, height, 300,
                               200, 1, 1, 0x21, 0, 0, 24, 0) for root in (*self.before, ROOT)]
        # Each window that a client makes would have a number from the second of these on.
        rest = struct.pack("<IIIIHHBBBBBBBB4x", 1, 0x200000, 0x1fffff, 0, 0, 65535, len(screens),
                           0, 0, 0, 32, 32, 8, 255) + b"".join(screens)
        return struct.pack("<BxHHH", 1, 11, 0, len(rest) // 4) + rest

    def answer(self, kind, detail, body):
        """The answer to a question: a byte, 24 bytes at the most, and what comes behind them. Or
        the number of an error."""
        if kind == 16:                                                              # InternAtom
            [length] = struct.unpack_from("<H", body)
            return 0, struct.pack("<I", self.atom(body[4:4 + length].decode())), b""
        if kind == 98:                                                          # QueryExtension
            there = self.shapes and body[4:9] == b"SHAPE"
            return 0, struct.pack("<BB", there, SHAPES if there else 0), b""
        if kind not in (3, 14, 15, 20, 40, SHAPES if self.shapes else 3):
            return 1                                                                # BadRequest
        [number] = struct.unpack_from("<I", body)
        window = self.windows.get(number)
        if number == ROOT:
            window = Window((0, 0, *self.size), self.holds)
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
