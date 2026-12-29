"""An X server that draws nothing, for the tests of what JobOS asks of one.

It speaks the protocol to the real `libxcb`, on a loopback port, and answers from what a test has
put into it. So the tests need no display, and they see what the library makes of an answer, of an
error and of a server that goes away.
"""

import contextlib
import ctypes
import itertools
import socket
import struct
import sys
import threading
import unittest

ROOT = 0x100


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


class Server:
    """`name` is what `DISPLAY` says of it, and `size` the display's width and height. The number of
    each question that came is in `asked`."""

    def __init__(self, width=640, height=480):
        self.size, self.asked, self.lock = (width, height), [], threading.Lock()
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
        screen = struct.pack("<IIIIIHHHHHHIBBBB", ROOT, 1, 0xffffff, 0, 0, width, height, 300, 200,
                             1, 1, 0x21, 0, 0, 24, 0)
        # Each window that a client makes would have a number from the second of these on.
        rest = struct.pack("<IIIIHHBBBBBBBB4x", 1, 0x200000, 0x1fffff, 0, 0, 65535, 1, 0, 0, 0, 32,
                           32, 8, 255) + screen
        return struct.pack("<BxHHH", 1, 11, 0, len(rest) // 4) + rest

    def answer(self, kind, detail, body):
        """The answer to a question: a byte, 24 bytes at the most, and what comes behind them. Or
        the number of an error."""
        if kind == 14:                                                              # GetGeometry
            [window] = struct.unpack("<I", body)
            if window != ROOT:
                return 9                                                            # BadDrawable
            return 24, struct.pack("<IhhHHH", ROOT, 0, 0, *self.size, 0), b""
        return 1                                                                    # BadRequest
