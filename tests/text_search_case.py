"""Records whose recordings and words a test chooses, for the tests of `jobos.server.text_search`
and of the requests and the commands that ask it.

A recording is written by the `Store` and by its `Texts`, and a stretch is deleted by
`jobos.server.deletion`, so the tests ask of records as a server has them."""

import contextlib
import functools
import http.client
import itertools
import json
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos import ring
from jobos.server import deletion, meetings, text_search, transcribe
from jobos.server import store as store_module
from jobos.server.app import Service, make_server
from jobos.server.archive import Archive
from jobos.server.store import Store
from tests import text_digest_hour as hour

T0 = 1773496800  # 2026-03-14 14:00:00 UTC, the start of a period
P = ring.PERIOD
ENGINE = "example 1.0"
SIZE = [1920, 1080]
OWNER = "owner-token-for-tests"

WAITS, FAILED = "waits", "failed"
"""What stands in the place of a picture's lines where it was not read yet, and where its reading
failed."""


def line(text: str, top: int = 100, left: int = 100, height: int = 18, width: int = 90) -> dict:
    return {"text": text, "left": left, "top": top, "width": width, "height": height}


def lines(what) -> list[dict]:
    """The lines of a picture. Those that are given as their text alone stand forty pixels below
    each other."""
    return [line(one, 40 * place) if isinstance(one, str) else one
            for place, one in enumerate([what] if isinstance(what, str) else what)]


@functools.cache
def _records() -> bytes:
    """A records file with the job `acme` and the computer `studio`. It is made once in a process,
    because a new file waits for the disk several times."""
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "server.db"
        store = Store(path, clock=lambda: float(T0))
        try:
            store.add_job("acme", "Acme Ltd")
            store.pair(store.invite("acme"), "studio", "linux")
        finally:
            store.close()
        return path.read_bytes()


class Case(unittest.TestCase):
    """The records of a server with the job `acme` and the computer `studio`."""

    maxDiff = None
    FILE = "server.db"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.now = T0 + 7200.0
        path = self.root / self.FILE
        path.parent.mkdir(exist_ok=True)
        path.write_bytes(_records())
        self.store = Store(path, clock=lambda: self.now)
        self.addCleanup(self.store.close)
        # A test writes many recordings, and none of them has to outlive the computer.
        self.store._connection.execute("PRAGMA synchronous = OFF")
        self.texts = self.store.screen_text
        [self.studio] = self.store.clients()

    def paired(self, name: str, job: str = "acme", identifier: str | None = None):
        """A computer that is paired with the job, under this identifier or a random one."""
        code = self.store.invite(job)
        chosen = mock.patch.object(store_module.secrets, "token_hex",
                                   return_value=identifier and identifier.removeprefix("c_"))
        with chosen if identifier else contextlib.nullcontext():
            return self.store.pair(code, name, "linux")[0]

    def recorded(self, start: int = T0, ended: int | None = None, client=None,
                 track: str = ring.VIDEO) -> dict:
        """Have the records hold a recording of which nothing was read."""
        client = client or self.studio
        name = ring.segment_name(track, start)
        sha256 = f"{start:064x}"
        self.store.record_segment(client.id, client.job, name, track, start, 10, sha256, ended)
        return {"client": client.id, "name": name, "sha256": sha256}

    def shown(self, start: int, *pictures, ended: int | None = None, client=None) -> dict:
        """A recording with these pictures. Each is a tuple: at which second of the recording its
        stretch begins, and its lines, `WAITS` or `FAILED`. A third value is the second at which it
        was taken, where that is another one. The last stretch goes to the recording's end, or for
        five seconds where that is not known."""
        begun = self.recorded(start, ended, client)
        begins = [round(1000 * picture[0]) for picture in pictures]
        taken = [round(1000 * picture[2]) if len(picture) > 2 else at
                 for picture, at in zip(pictures, begins)]
        last = begins[-1] + 5000 if ended is None else round(1000 * (ended - start))
        chosen = [[at, since, until, 2 if picture[1] == WAITS else 1] for at, since, until, picture
                  in zip(taken, begins, [*begins[1:], last], pictures)]
        read = [[at, None if picture[1] == FAILED else lines(picture[1])]
                for at, picture in zip(taken, pictures) if picture[1] != WAITS]
        self.assertTrue(self.texts.write(begun, ENGINE, size=SIZE, chosen=chosen, read=read))
        return begun

    def give_up(self, begun: dict) -> None:
        """Have the pictures of a recording fail to be got out until it is given up."""
        for _ in range(2):
            self.texts.write(begun, ENGINE, failure="Its pictures could not be got out.")

    def invented_hour(self) -> None:
        """Have the records hold the hour of `tests/text_digest_hour.py`, and `studio` be the
        computer that recorded it. The text of the hour names a meeting, whose identifier has a part
        of the computer's."""
        self.studio = self.paired("studio", identifier=hour.CLIENT)
        for _, pictures in itertools.groupby(hour.pictures(),
                                             key=lambda picture: picture["recording"]):
            # A recorder names a file by the second in which it begins, and the hour names each by
            # its period.
            pictures = list(pictures)
            start = int(pictures[0]["from"])
            begun = self.recorded(start, int(pictures[-1]["to"]))
            moments = [[round(1000 * (picture[key] - start)) for key in ("at", "from", "to")]
                       for picture in pictures]
            self.texts.write(begun, ENGINE, size=SIZE, chosen=[[*moment, 1] for moment in moments],
                             read=[[at, picture["lines"]]
                                   for (at, _, _), picture in zip(moments, pictures)])
        [meeting] = hour.asked()["computers"][0]["meetings"]
        self.store.set_meetings("acme", self.studio.id, 0, [
            {"start": meeting["start"], "end": meeting["end"], "sound": "0" * 64}])
        self.store.mark_meeting("acme", meeting["id"], "ready")

    def delete(self, first: int, last: int, *clients) -> None:
        """Have a stretch deleted, as the owner does it."""
        archive, state = Archive(self.root / "data"), self.root / "state"
        made = deletion.Deletions(
            self.store, archive,
            meetings.Pass(self.store, archive, clock=self.store.clock,
                          maker=transcribe.Maker(self.store, archive, state, {})),
            state, clock=self.store.clock)
        asked = {"from": first, "to": last,
                 "clients": [client.id for client in clients or [self.studio]]}
        # A deletion looks for pictures of the job in the temporary directory, and this account's
        # may hold some of a real job of that name.
        with mock.patch.object(tempfile, "tempdir", str(self.root)):
            removed = made.by_owner("acme", {**asked, "dry": True})["removed"]
            made.by_owner("acme", {**asked, "within": removed})

    def search(self, question: str, **more) -> dict:
        return text_search.search(self.store, "acme", question, **more)

    def places(self, question: str, **more) -> list[dict]:
        return self.search(question, **more)["places"]

    def found(self, question: str, **more) -> list[tuple[float, float]]:
        """From when to when the places are, in seconds after 14:00, the newest first."""
        return [(round(place["from"] - T0, 3), round(place["to"] - T0, 3))
                for place in self.places(question, **more)]


class Served(Case):
    """These records behind a real listener on a free loopback port."""

    def setUp(self):
        super().setUp()
        self.service = Service(self.store, Archive(self.root / "data"), OWNER,
                               clock=self.store.clock)
        server = make_server(self.service)
        self.addCleanup(server.server_close)
        threading.Thread(target=server.serve_forever, args=(0.02,), daemon=True).start()
        self.addCleanup(server.shutdown)
        self.address = server.server_address[:2]

    def ask(self, path: str, token: str | None = OWNER, method: str = "GET",
            headers: dict | None = None) -> tuple[int, dict, dict]:
        """One request. Returns the status, the answer and the answer's headers."""
        sent = dict(headers or {}, **({"Authorization": f"Bearer {token}"} if token else {}))
        connection = http.client.HTTPConnection(*self.address, timeout=60)
        try:
            connection.request(method, path, headers=sent)
            response = connection.getresponse()
            return response.status, json.loads(response.read()), dict(response.headers)
        finally:
            connection.close()
