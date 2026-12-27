"""What the tests of a deletion on the server share: the records, the archive and the service in
a temporary directory, computers that deliver to them, and a clock that stands still until a
test moves it."""

import hashlib
import http.client
import io
import json
import logging
import secrets
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, ring
from jobos.server import deletion, meetings, transcribe
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the start of a period
P = ring.PERIOD
NOW = T0 + 6 * 3600

WAIT = 10
"""Seconds after which a thread that should have ended is given up."""

SIZES = {"q": 60_000, "L": 900_000, "Q": 200_000}
"""The bytes of a side in a period: of a quiet one, of one in which somebody talked, and of a
quiet one that another recorder wrote."""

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
        # A test can end with a child of the maker still at work, which is ended on the way
        # out. For a moment after that, Windows can refuse to remove the file that the child
        # printed into.
        self.addCleanup(files.patiently, tmp.cleanup)
        self.tmp = Path(tmp.name)
        # A deletion looks for pictures in the temporary directory, which here is the test's.
        self.temp = self.tmp / "temp"
        self.temp.mkdir()
        patch = mock.patch.object(tempfile, "tempdir", str(self.temp))
        patch.start()
        self.addCleanup(patch.stop)
        self.data = self.tmp / "data"
        self.now = NOW
        self.store = Store(self.data / "server.db", clock=self.clock)
        self.addCleanup(self.store.close)
        self.archive = Archive(self.data)
        self.service = Service(self.store, self.archive, "the owner's token", clock=self.clock)
        self.state = self.tmp / "state"
        self.state.mkdir()
        self.maker = transcribe.Maker(self.store, self.archive, self.state, {})
        self.addCleanup(self.maker.end)
        self.watch = meetings.Pass(self.store, self.archive, clock=self.clock, maker=self.maker)
        self.deletions = self.service.deletions = self.another()
        self.store.add_job("acme", "Acme Ltd")
        self.tokens = {}
        # What cannot be removed is a warning, and Python prints one that no handler takes.
        handler = logging.NullHandler()
        logging.getLogger("jobos.server").addHandler(handler)
        self.addCleanup(logging.getLogger("jobos.server").removeHandler, handler)

    def another(self, **more) -> deletion.Deletions:
        """What deletes over these records and this archive, as a server that starts makes
        it."""
        return deletion.Deletions(self.store, self.archive, self.watch, self.state,
                                  clock=self.clock, **more)

    def clock(self) -> float:
        return self.now

    def paired(self, name: str = "laptop", system: str = "linux", job: str = "acme"):
        """A computer that is paired with the job."""
        client, self.tokens[name] = self.store.pair(self.store.invite(job), name, system)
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

    # Meetings and what is written of them

    def meetings(self, job: str = "acme") -> list[tuple[int, int, str]]:
        """The job's meetings: when each begins and ends, in periods from `T0`, and where its
        transcript stands."""
        return [((found["start"] - T0) // P, (found["end"] - T0) // P, found["state"])
                for found in self.store.meetings(job)]

    def transcribed(self, meeting: dict, said: str = "what was said") -> tuple[Path, Path]:
        """Have the transcript of a meeting kept and noted as ready. Its two files."""
        document, words = transcribe.kept(self.data, meeting["job"], meeting["id"])
        files.write_json(document, {"input": meeting["sound"], "turns": [], "said": said})
        files.write_atomic(words, said)
        self.assertTrue(self.store.mark_meeting(meeting["job"], meeting["id"], "ready"))
        return document, words

    def written(self, kind: str, title: str, job: str = "acme", **more) -> dict:
        """A note of the job. That of a meeting is written from its transcript, so this has the
        records say that the transcript is ready."""
        if kind == "meeting":
            self.assertTrue(self.store.mark_meeting(job, more["meeting"], "ready"))
        return self.store.notes.write(job, {"kind": kind, "title": title, "text": "What was "
                                            "said.", **more})[0]

    # Deleting

    def plan(self, first: int, last: int, job: str = "acme", **more) -> dict:
        """What the owner is told that a deletion would remove."""
        return self.deletions.by_owner(job, {"from": first, "to": last, "dry": True, **more})

    def delete(self, first: int, last: int, job: str = "acme", **more) -> dict:
        """The owner looks at the plan, confirms it and has the stretch deleted."""
        shown = self.plan(first, last, job, **more)["removed"]
        return self.deletions.by_owner(job, {
            "from": first, "to": last, "within": shown or {"from": first, "to": last}, **more})

    def asks(self, client, first: int, last: int, request: str | None = None) -> dict:
        """A recorded computer has a stretch of its own recordings deleted."""
        return self.deletions.by_client(client, {"id": request or secrets.token_hex(16),
                                                 "from": first, "to": last})

    def names(self, client) -> list[str]:
        """The recordings of a computer that the records hold."""
        return [row["name"] for row in self.store.segments(client.job)
                if row["client"] == client.id]

    def held(self, client) -> list[str]:
        """The files of a computer that are under the data directory, finished or not."""
        return sorted(path.name for path in self.data.rglob("*")
                      if path.is_file() and client.id in path.parts)

    # The listener

    def listening(self) -> None:
        """Serve the service on this computer until the test ends."""
        server = make_server(self.service)
        thread = threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True)
        thread.start()
        self.addCleanup(server.server_close)
        self.addCleanup(thread.join, WAIT)
        self.addCleanup(server.shutdown)
        self.port = server.server_address[1]

    def ask(self, method: str, path: str, token: str | None, body=None, headers=None):
        """One request to the listener. Its status and its answer."""
        headers = dict(headers or {})
        if token:
            headers["Authorization"] = "Bearer " + token
        if not isinstance(body, bytes):
            body = json.dumps(body).encode() if body is not None else b""
        connection = http.client.HTTPConnection("127.0.0.1", self.port, timeout=WAIT)
        try:
            connection.request(method, path, body, headers)
            response = connection.getresponse()
            return response.status, json.loads(response.read())
        finally:
            connection.close()
