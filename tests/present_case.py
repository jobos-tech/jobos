"""What the tests of the questions about the last minutes share: a server and a recorder in one
home, and a clock that moves while somebody waits.

The recorder is a stand-in. It follows the request in the state directory as the real one does
(`tests/test_recorder_first_film.py`), and its upload loop delivers what it has closed.
"""

import json
from unittest import mock

from jobos import files, paths, ring
from jobos.client import pairing
from jobos.client.recorder import supervisor
from jobos.server import present
from tests.care_records_case import P, T0
from tests.text_pass_case import Reading

SAYS = {"video": {"state": "running"}, "audio": {"state": "running"},
        "capture": {"gate": "recording"}}
"""The status of a recorder that records."""


class Ending:
    """Stands in the place of the event that ends the server. Whoever waits with it lets the time of
    the test go by, and `meanwhile` happens then."""

    def __init__(self, moves):
        self.moves, self.over = moves, False
        self.waits: list[float] = []

    def is_set(self) -> bool:
        return self.over

    def wait(self, seconds: float) -> bool:
        if self.over:
            raise AssertionError("somebody waits on although the server ends")
        self.waits.append(seconds)
        self.moves(seconds)
        return self.over


class Case(Reading):
    """The job `acme` with the computer `studio`, which is the server's own. It began a film at the
    beginning of the period that begins at `T0`, and the test is 100 seconds into it."""

    def setUp(self):
        super().setUp()
        self.dirs = paths.Dirs(config=self.tmp / "config", data=self.data, state=self.state)
        self.pairs("studio", self.studio)
        self.records(**SAYS)
        self.runs = True
        claimed = mock.patch.object(supervisor, "claimed", lambda _root: self.runs)
        claimed.start()
        self.addCleanup(claimed.stop)
        self.film: float | None = T0        # when the film began that is open, None without one
        self.takes = 2                      # seconds from the end of a film to its arrival
        self.obeys = True                   # whether the recorder knows the request
        self.sending: list[tuple[float, int, int]] = []
        self.requests: list[dict] = []
        self.steps: list = []               # what else happens while somebody waits
        self.now = T0 + 100.0
        self.ending = Ending(self.moves)
        self.present = present.Present(self.store, self.reading.settings, self.dirs, self.reading,
                                       self.ending, self.ticks)

    # The computer

    def pairs(self, name: str, client, job: str = "acme") -> None:
        """This home holds the pairing of that computer."""
        pairing.save(self.dirs, pairing.Pairing(
            "http://127.0.0.1:8760", client.id, self.tokens[name], {"slug": job}))

    def records(self, **status) -> None:
        """What the status of the recorder says from now on."""
        files.write_json(self.data / "ring" / "status.json", status)

    def gate(self, word: str) -> None:
        self.records(**SAYS | {"capture": {"gate": word}})

    @property
    def asked_for(self):
        """The request to the recorder that waits."""
        return supervisor.film_request(self.state)

    def closes(self) -> None:
        """The film ends now, and the next one begins."""
        start, ended = int(self.film), int(self.now)
        self.sending.append((self.now + self.takes, start, ended))
        self.film = self.now

    def moves(self, seconds: float) -> None:
        """Let the time go by, a quarter of a second at a time."""
        while seconds > 0:
            step = min(seconds, 0.25)
            seconds -= step
            self.now += step
            self.ticks.now += step
            self.happens()

    def happens(self) -> None:
        self.recorder_looks()
        for at, start, ended in self.sending[:]:
            if self.now >= at:
                self.sending.remove((at, start, ended))
                self.arrives(start, ended)
                self.reading.wake()
        for step in self.steps[:]:
            step()

    def arrives(self, start: int, ended: int) -> None:
        self.deliver(self.studio, start, ended)

    def recorder_looks(self) -> None:
        if self.film is None:
            return
        if self.now // P != self.film // P:
            self.closes()                   # with the period, whoever asks
            files.remove(self.asked_for)
        if self.obeys and self.asked_for.is_file():
            left = ring.period_end(int(self.film)) - self.now
            if json.loads(self.asked_for.read_text(encoding="utf-8"))["at"] > self.now:
                self.asked_for.unlink()     # one that comes from the future is dropped
            elif (self.now - self.film >= supervisor.SHORTEST_SECONDS
                    and left > supervisor.NEAR_A_CUT_SECONDS):
                self.requests.append(json.loads(self.asked_for.read_text(encoding="utf-8")))
                self.asked_for.unlink()
                self.closes()

    def reader_works(self, seconds: float = 1.0) -> None:
        """The process that reads needs so many seconds for the first go at a recording, and rests
        for three times as long after it unless somebody waits. The server looks at it each time
        that somebody does."""
        begun: dict = {}

        def step() -> None:
            self.reading.look()
            child = self.reading.child
            if child is None or child.returncode is not None:
                return
            since = begun.setdefault(id(child), self.now)
            hurries = (self.work / "hurry").exists()
            if self.now - since >= seconds * (1 if hurries else 4):
                child.reads((0, "first"), (10000, "last"))
                child.is_done()

        self.steps.append(step)

    # What is asked

    def asks(self, what: str = present.PICTURE, wait: float = 30, job: str = "acme",
             since: float | None = None) -> dict:
        """The answer, and in `self.waited` for how many seconds it was waited."""
        before = self.ticks.now
        told = self.present.told(job, what, wait, since=since)
        self.waited = self.ticks.now - before
        return told

    def own(self, *given, **more) -> tuple:
        """What it says of the server's own computer: up to when, in seconds from `T0`, up to when
        in part where it says that, and why."""
        told = self.asks(*given, **more)
        [one] = [one for one in told["computers"] if one["client"] == self.studio.id]
        self.assertEqual(set(one) - {"in_part_to"}, {"client", "up_to", "why"})
        ends = [one[key] for key in ("up_to", "in_part_to") if key in one]
        return *(None if end is None else end - T0 for end in ends), one["why"]
