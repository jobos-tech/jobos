"""A made-up X server for the tests of `jobos.client.icon_linux`: it knows how old the last key is.

The face asks it with the system's own libraries for X, which want the whole greeting of a display.
What they send here is answered by the X protocol, as far as the counters of the extension SYNC
need it. Everything else that they ask for is not there.
"""

import socket
import struct
import threading

NAME, KEY = b"MIT-MAGIC-COOKIE-1", bytes(range(16))
"""What a login has in its file of X keys. The server lets in nobody without it."""

SYNC = 140
"""The number under which this server has the extension."""

ROOT, VISUAL, COLORS = 0x100, 0x21, 0x20


def _padded(data):
    return data + bytes(-len(data) % 4)


def key_file():
    """The content of a file with the key, for every display."""
    def counted(data):
        return struct.pack(">H", len(data)) + data
    return struct.pack(">H", 0xFFFF) + b"".join(map(counted, (b"", b"", NAME, KEY)))


class Server:
    """The server behind the socket `path`, whose name is a display for the libraries too. `idle`
    are the milliseconds that it tells, None for a server that has no such counter."""

    def __init__(self, test, path, idle):
        self.path, self.idle, self.greeted, self.refused = str(path), idle, 0, 0
        self.left = threading.Event()       # somebody who was let in has gone
        self.listener = socket.socket(socket.AF_UNIX)
        self.listener.bind(self.path)
        self.listener.listen()
        self.thread = threading.Thread(target=self._serve)
        self.thread.start()
        test.addCleanup(self.close)

    def close(self):
        self.listener.shutdown(socket.SHUT_RDWR)
        self.thread.join()
        self.listener.close()

    def _serve(self):
        while True:
            try:
                connection, _ = self.listener.accept()
            except OSError:
                return      # closed
            with connection, connection.makefile("rb") as sent:
                if self._greet(connection, sent):
                    self._answer(connection, sent)
                    self.left.set()

    def _greet(self, connection, sent):
        _order, _major, _minor, name, key = struct.unpack("<BxHHHH2x", sent.read(12))
        given = sent.read(name + -name % 4)[:name], sent.read(key + -key % 4)[:key]
        if given != (NAME, KEY):
            self.refused += 1
            reason = b"No key"
            connection.sendall(struct.pack("<BBHHH", 0, len(reason), 11, 0, 2) + _padded(reason))
            return False
        self.greeted += 1
        visual = struct.pack("<IBBHIIII", VISUAL, 4, 8, 256, 0xFF0000, 0xFF00, 0xFF, 0)
        screen = struct.pack("<IIIIIHHHHHHIBBBB", ROOT, COLORS, 0xFFFFFF, 0, 0, 800, 600, 200, 150,
                             1, 1, VISUAL, 0, 0, 24, 1)
        screen += struct.pack("<BxH4x", 24, 1) + visual
        rest = (struct.pack("<IIIIHHBBBBBBBB4x", 1, 0x200000, 0x1FFFFF, 0, 4, 0xFFFF, 1, 1, 0, 0,
                            32, 32, 8, 255)
                + b"Test" + struct.pack("<BBB5x", 24, 32, 32) + screen)
        connection.sendall(struct.pack("<BxHHH", 1, 11, 0, len(rest) // 4) + rest)
        return True

    def _answer(self, connection, sent):
        number = 0
        while head := sent.read(4):
            what, more, length = struct.unpack("<BBH", head)
            body, number = sent.read(4 * length - 4), number + 1
            answer = self._reply(what, more, body)
            if answer is not None:
                first, data = answer
                data = _padded(data.ljust(24, b"\0"))
                connection.sendall(struct.pack("<BBHI", 1, first, number & 0xFFFF,
                                               (len(data) - 24) // 4) + data)

    def _reply(self, what, more, body):
        """The second byte of a reply and what stands in it, None for what has none."""
        if what == 98:                      # is that extension there?
            size = struct.unpack("<H", body[:2])[0]
            there = body[4:4 + size] == b"SYNC"
            return 0, struct.pack("<BBBB", there, SYNC if there else 0, 0, 0)
        if what in (20, 43):                # a property of a window; and whether all has arrived
            return 0, b""
        if what == SYNC and more == 0:      # which version?
            return 0, struct.pack("<BB", 3, 1)
        if what == SYNC and more == 1:      # the counters
            named = [(7, b"SERVERTIME")] + [(8, b"IDLETIME")] * (self.idle is not None)
            return 0, struct.pack("<I20x", len(named)) + b"".join(
                struct.pack("<IiI", number, 0, 4) + _padded(struct.pack("<H", len(name)) + name)
                for number, name in named)
        if what == SYNC and more == 5:      # one of them
            [number] = struct.unpack("<I", body)
            told = self.idle if number == 8 else 1
            return 0, struct.pack("<iI", told >> 32, told & 0xFFFFFFFF)
        return None
