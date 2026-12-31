"""A recorded computer and stand-ins for what is around it, for the tests of deleting a stretch
there: its server, a recorder that runs beside a command, and the person at the keyboard.

The server's stand-in takes the place of the connection (`Api._send`), so a request is what the
client really sends, and no test opens a socket. It answers as a server does that can delete: to
a request for a deletion, and to a delivery into a stretch that was deleted. The recorder's is the
status file that a recorder writes, and the flag that it looks at.
"""

import contextlib
import errno
import io
import json
import os
import re
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import autostart, cli, files, paths, ring
from jobos.client import cli as client_cli
from jobos.client import deletions, icon, pairing
from jobos.client import run as client_run
from jobos.client.api import Api
from jobos.client.recorder import needs
from jobos.setup import Terminal

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the beginning of a period
NOW = T0 + 1051  # 10:32:31
TOKEN = "the-token-from-pairing"
MINUTES = 600

STILL_HERE = ("A deletion is not finished: something of what this computer recorded from {} to {} "
              "is still on this computer. Nothing of it is sent, and the recorder deletes it as "
              "soon as it can, while it runs.")
"""What `jobos client status` and `jobos client leave` say of one whose recordings are not all gone,
with the two ends of its stretch to be filled in."""


class Clock:
    """The clock of a module, which moves only when that module waits or a test moves it. The rest
    of the module `time` is the real one."""

    def __init__(self, now=NOW):
        self.now, self.waits = now, []
        self.passes = lambda: None      # what happens in the world while the module waits

    def time(self):
        return self.now

    monotonic = time

    def sleep(self, seconds):
        self.waits.append(seconds)
        if len(self.waits) > 500:
            raise AssertionError("this waits without an end")
        self.now += seconds
        self.passes()

    def __getattr__(self, name):
        return getattr(time, name)


class Server:
    """What the server keeps of one computer, and what it answers it."""

    def __init__(self, clock):
        self.clock = clock
        self.requests = []          # the method and the address of each, but for a look
        self.kept = {}              # the recordings: the start and the end of each by its name
        self.parts = {}             # what has arrived of a delivery that is not finished
        self.asked = []             # the body of each request for a deletion
        self.looked = []            # and of each that asks what one would delete, a look
        self.older = False          # it does not know a look, as an older JobOS
        self.stretches = []         # what was deleted, each from its first moment to its last
        self.answers = {}           # the answer to each deletion by its identifier
        self.counts = {"meetings": 0, "notes": 0, "unfinished": 0}
        self.refuses = None         # the status, the word and the sentence of a refusal
        self.away = False           # nothing answers
        self.loses = False          # what is asked is done, and the answer never arrives
        self.ended = None           # the word for a pairing that has ended
        self.when = {}              # what happens as the first piece of a recording arrives
        self.sees = lambda path: None       # what happens as a request arrives

    def send(self, _api, method, path, body, headers):
        """In the place of `Api._send`."""
        if self.away:
            raise ConnectionRefusedError(111, "Connection refused")
        looks = path == "/v1/delete" and b'"dry"' in body
        if not looks:
            self.requests.append((method, path))
            self.sees(path)
        status, answer = self.answer(method, path, body, headers)
        if self.loses:
            raise ConnectionResetError(104, "Connection reset by peer")
        return status, json.dumps(answer).encode("utf-8")

    def answer(self, method, path, body, headers):
        if headers.get("Authorization") != f"Bearer {TOKEN}":
            return 401, {"error": "unauthorized", "message": "this request needs a token"}
        if self.ended:
            return 410, {"error": self.ended, "message": "this pairing has ended"}
        if (method, path) == ("POST", "/v1/status"):
            return 200, {"ok": True, "job": {"slug": "acme"}, "time": self.clock.time()}
        if (method, path) == ("POST", "/v1/leave"):
            self.ended = "left"
            return 200, {"ok": True}
        if (method, path) == ("POST", "/v1/delete"):
            return self.delete(json.loads(body))
        if method == "PUT" and path.startswith("/v1/segments/"):
            return self.delivery(path.removeprefix("/v1/segments/"), body, headers)
        return 404, {"error": "not_found", "message": "nothing is served at this address"}

    def delete(self, body):
        dry = body.get("dry") is True
        (self.looked if dry else self.asked).append(body)
        if dry and self.older:
            return 400, {"error": "bad_request", "message": "a request to delete has no key dry"}
        if self.refuses:
            status, error, message = self.refuses
            return status, {"error": error, "message": message}
        if dry or body["id"] not in self.answers:
            first, last = body["from"], body["to"]
            if not first < last <= self.clock.time():
                return 400, {"error": "bad_stretch", "message": "the stretch has not ended"}
            gone = {name: held for name, held in self.kept.items()
                    if ring.may_hold(*held, first, last)}
            answer = {
                "number": None if dry else len(self.answers) + 1, "recordings": len(gone),
                "bytes": 2000 * len(gone), **self.counts,
                "removed": {"from": min(start for start, _ended in gone.values()),
                            "to": max(ended for _start, ended in gone.values())}
                if gone else None}
            if dry:
                return 200, answer
            self.stretches.append((first, last))
            for name in gone:
                del self.kept[name]
            self.answers[body["id"]] = answer
        return 200, self.answers[body["id"]]

    def delivery(self, name, data, headers):
        first, total = re.fullmatch(r"bytes (\*|\d+)(?:-\d+)?/(\d+)",
                                    headers["Content-Range"]).groups()
        start, ended = ring.parse_name(name)[1], int(headers["X-JobOS-Ended"])
        if first != "*" and name in self.when:
            self.when.pop(name)()
        if any(ring.may_hold(start, ended, *stretch) for stretch in self.stretches):
            self.kept.pop(name, None)
            self.parts.pop(name, None)
            return 200, {"complete": True, "received": int(total), "deleted": True}
        if first != "*":
            self.parts[name] = self.parts.get(name, b"") + data
        if name not in self.kept and len(self.parts.get(name, b"")) < int(total):
            return 200 if first == "*" else 202, {
                "complete": False, "received": len(self.parts.get(name, b""))}
        self.parts.pop(name, None)
        self.kept[name] = (start, ended)
        return 201, {"complete": True, "received": int(total)}


class Computer(unittest.TestCase):
    """A computer with a home of its own, paired with the stand-in. JobOS has no icon on it, also
    where it is a Mac: `tests.test_icon_status` gives it one."""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home = Path(tmp.name) / "client"
        self.enterContext(mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)}))
        self.dirs = paths.prepare(paths.dirs())
        self.root = pairing.ring_dir(self.dirs)
        self.root.mkdir()
        self.flag = pairing.paused_flag(self.dirs)
        self.known = pairing.Pairing(server="http://192.0.2.10:8760", client="c_0123456789ab",
                                     token=TOKEN, job={"slug": "acme", "name": "Acme Ltd"})
        # A computer sends no recording that is older than its pairing. This one was paired on the
        # day before.
        self.enterContext(mock.patch.object(pairing, "time", Clock(T0 - 86400)))
        pairing.save(self.dirs, self.known)
        self.clock = Clock()
        for module in (deletions, client_cli):
            self.enterContext(mock.patch.object(module, "time", self.clock))
        self.server = Server(self.clock)
        self.enterContext(mock.patch.object(
            Api, "_send", lambda api, *request: self.server.send(api, *request)))
        self.enterContext(mock.patch.dict(icon._FACES, clear=True))
        # The programs of the computer on which the tests run are not asked for.
        self.enterContext(mock.patch.object(needs, "programs_gone", lambda *_: []))

    # The ring

    def recording(self, track, start, ended=None, where=None, size=2000):
        """A recording in the ring, or in the directory `where`, that was last written in the
        second `ended`, by default at the end of its period. Returns its name."""
        name = ring.segment_name(track, start)
        path = (where or self.root) / name
        path.write_bytes(ring.CLUSTER + bytes(size - len(ring.CLUSTER)))
        ended = ring.period_end(start) if ended is None else ended
        os.utime(path, (ended, ended))
        return name

    def aside(self, job="globex", stamp="20260313T080000"):
        """A directory of recordings that were set aside when the computer was paired anew."""
        where = client_run.set_aside_dir(self.dirs) / f"{stamp}-{job}"
        where.mkdir(parents=True)
        return where

    def in_the_ring(self):
        return [segment.name for segment in ring.list_segments(self.root)]

    def in_use(self, *names):
        """Let these recordings be in use by another program, as Windows does not remove one."""
        remove = files.remove

        def refused(path):
            if Path(path).name in names:
                raise PermissionError(13, "in use", str(path))
            return remove(path)

        return mock.patch.object(files, "remove", refused)

    def unreadable(self):
        """Let the file of the deletions be one that opens and cannot be read, as on a disk that
        fails. The error of the system names no file then."""
        read = files.read_json

        def reads(path, default=None):
            if Path(path) == deletions.deletions_file(self.dirs):
                raise OSError(errno.EIO, "Input/output error")
            return read(path, default)

        return mock.patch.object(files, "read_json", reads)

    # The recorder

    def paused_and_closed(self):
        """Pause recording, with a recorder that says it has closed its files for the pause."""
        self.flag.touch()
        self.recorder_says("no_signal")

    def recorder_says(self, state):
        """Write the status of a recorder whose writers are in this state, after the pause."""
        status = self.root / "status.json"
        files.write_json(status, {"video": {"state": state}, "audio": {"state": state}})
        if self.flag.exists():
            later = self.flag.stat().st_mtime_ns + 10 ** 9
            os.utime(status, ns=(later, later))

    def a_recorder_runs(self, closes_after=4):
        """Let a recorder run beside the command. It closes its files this many seconds after
        a pause began, and says so in its status. With None it never does."""
        self.enterContext(mock.patch.object(autostart, "runs", lambda role: role == "client"))
        self.recorder_says("running")
        began = []

        def passes():
            if not self.flag.exists():
                return began.clear()
            began[:] = began or [self.clock.now]
            if closes_after is not None and self.clock.now - began[0] >= closes_after:
                for segment in ring.list_segments(self.root)[-2:]:
                    os.utime(self.root / segment.name, (self.clock.now, self.clock.now))
                self.recorder_says("no_signal")

        self.clock.passes = passes

    # Deletions

    def deletion(self, first, last, ago=MINUTES, known=True, **more):
        """Write down a deletion that was asked for `ago` seconds ago, by default so long that
        the command that asked for it is no longer at work."""
        self.clock.now -= ago
        made = deletions.add(self.dirs, first, last, self.known if known is True else known)
        self.clock.now += ago
        return deletions.note(self.dirs, made, **more) if more else made

    def entry(self):
        """The one deletion that is kept."""
        [entry] = deletions.entries(self.dirs)
        return entry

    # Passes and commands

    def loop(self, report_every=3600.0):
        """The upload loop, for the test to make its passes."""
        loop = client_run._Loop(self.dirs, 15.0, report_every)
        self.addCleanup(loop.close)
        return loop

    def command(self, *words):
        """Run `jobos client` with these words. Returns its status and what it printed."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            status = cli.main(["client", *words])
        return status, out.getvalue(), err.getvalue()

    def delete(self, *words, types="y"):
        """Run `jobos client delete` with these words, for a person who types this at its
        question, or who does what a function does that is given. With None nobody is there. The
        question is kept in `question`, None where none was asked."""
        self.question = None

        def answer(question):
            self.question = question
            return types() if callable(types) else types

        with mock.patch.object(Terminal, "interactive", return_value=types is not None), \
                mock.patch("builtins.input", answer):
            return self.command("delete", *words)

    def at(self, seconds):
        """A moment as the command prints it: with its date unless that is today's."""
        there, today = time.localtime(seconds), time.localtime(self.clock.now)
        return time.strftime("%H:%M:%S" if there[:3] == today[:3] else "%Y-%m-%d %H:%M:%S", there)
