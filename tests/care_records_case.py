"""What the tests of a deletion on the server share: the records, the archive and the service in
a temporary directory, computers that deliver to them, and a clock that stands still until a
test moves it."""

import hashlib
import io
import tempfile
import threading
import unittest
from pathlib import Path

from jobos import ring
from jobos.server.app import Service
from jobos.server.archive import Archive
from jobos.server.store import Store

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period
P = ring.PERIOD
NOW = T0 + 6 * 3600

WAIT = 10
"""Seconds after which a thread that should have ended is given up."""

SIZES = {"q": 60_000, "L": 900_000}
"""The bytes of a side in a period: of a quiet one, and of one in which somebody talked."""

MOMENT = 0.2
"""Seconds that a thread is given to do what it must not do."""


def content(name: str, size: int = 100) -> bytes:
    """Bytes for the recording `name`, which differ from those of every other."""
    return (hashlib.sha256(name.encode()).digest() * (size // 32 + 1))[:size]


class Held(io.BytesIO):
    """The body of a request whose bytes do not arrive before the test lets them."""

    def __init__(self, data: bytes):
        super().__init__(data)
        self.asked = threading.Event()
        self.come = threading.Event()

    def read(self, size: int = -1) -> bytes:
        self.asked.set()
        if not self.come.wait(WAIT):
            raise TimeoutError("the test never let the bytes come")
        return super().read(size)


class Doing(threading.Thread):
    """`work` in a thread of its own, with what it returned or raised."""

    def __init__(self, work, *given, **named):
        super().__init__(daemon=True)
        self.work, self.given, self.named = work, given, named
        self.answer = self.error = None
        self.start()

    def run(self):
        try:
            self.answer = self.work(*self.given, **self.named)
        except BaseException as error:
            self.error = error

    def ended(self) -> bool:
        self.join(WAIT)
        return not self.is_alive()

    def waits(self) -> bool:
        """Whether it is still at work after the moment in which it could have ended."""
        self.join(MOMENT)
        return self.is_alive()


class Case(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.data = self.tmp / "data"
        self.now = NOW
        self.store = Store(self.data / "server.db", clock=self.clock)
        self.addCleanup(self.store.close)
        self.archive = Archive(self.data)
        self.service = Service(self.store, self.archive, "the owner's token", clock=self.clock)
        self.store.add_job("acme", "Acme Ltd")

    def clock(self) -> float:
        return self.now

    def paired(self, name: str = "laptop", system: str = "linux", job: str = "acme"):
        """A computer that is paired with the job."""
        client, _ = self.store.pair(self.store.invite(job), name, system)
        return client

    def request(self, client, name: str, data: bytes, ended: int | None = None, source=None):
        """The one request that brings the whole of a recording. Its status and answer."""
        return self.service.upload(
            client, name, f"bytes 0-{len(data) - 1}/{len(data)}",
            hashlib.sha256(data).hexdigest(), len(data), source or io.BytesIO(data),
            None if ended is None else str(ended))

    def question(self, client, name: str, data: bytes, ended: int | None = None):
        """The request that asks where the delivery of a recording stands."""
        return self.service.upload(
            client, name, f"bytes */{len(data)}", hashlib.sha256(data).hexdigest(), 0,
            io.BytesIO(), None if ended is None else str(ended))

    def deliver(self, client, start: int, ended: int | None = None, track: str = ring.VIDEO,
                size: int = 100) -> str:
        """Have the server take the recording that began at `start`. Its name."""
        name = ring.segment_name(track, start)
        status, answer = self.request(client, name, content(name, size), ended)
        self.assertEqual((status, answer), (201, {"complete": True, "received": size}))
        return name

    def file(self, client, name: str) -> Path:
        """Where the archive keeps a recording."""
        return self.archive.path(client.job, client.id, name)

    def day(self, client, start: int, periods: str, measured: bool = True) -> list[str]:
        """Have the server take a sound recording for each letter of `periods`, one period
        each from `start` on: `q` for a quiet one, `L` for one in which somebody talked, and
        `.` for a period that was not recorded. Each ends a second before the next begins.
        Their names. With `measured`, what the pass would have measured of each is noted."""
        names = []
        for number, kind in enumerate(periods):
            begin = start + number * P
            if kind == ".":
                continue
            name = self.deliver(client, begin, begin + P - 1, ring.AUDIO)
            if measured:
                self.store.note_sound(client.id, client.job, name, begin,
                                      self.store.segment(client.id, name)["sha256"],
                                      {"far": SIZES[kind], "near": SIZES["q"],
                                       "seconds": float(P)})
            names.append(name)
        return names
