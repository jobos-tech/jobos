"""The page: what the server shows of a job to a browser on this computer, and how that
browser signs in.

The page is the files of `FILES` in `pagefiles`, written by hand and shipped with the package:
one HTML file at `/`, and its style sheets and the modules of its script under `/page/`. They hold
nothing of anybody's recordings and are served without a key. What the page shows it asks the
server for, as the script of a signed-in browser. The page and the server that answers it
belong together, so a server reads these files when it starts and shows that page until
it ends (`load`).

The owner token is for programs of the owner's account and never reaches a browser. A
browser gets less, in two steps:

1. `jobos server page` asks the running server, with the owner token, for a **ticket**
   (`POST /v1/owner/page-ticket`): 32 random bytes that are good once, for two minutes.
   It prints the page's address with the ticket after the `#`. That part of an address is
   not sent to a server, so the ticket reaches no log on its way.
2. The page's script exchanges the ticket (`POST /v1/page/session`, the ticket in the
   body) for a **page key**: 32 random bytes that are good for twelve hours. The script
   keeps the key in the tab and sends it as a bearer token with every request.

There are two kinds of keys: one that may change something, and one that only looks, for a
person who shows the screen to others. The kind is decided with the ticket, for which `jobos
server page --read-only` asks with `read_only`. The exchange says which kind the key is, and
it stays that for as long as it is good.

A page key opens what stands on one of two lists and nothing else, whatever the method and
the address. `READS` has what the page shows of a job, each with `GET`. `CHANGES` has what a
key of the first kind may change, each with `POST` and with the body that the page may send:
an address alone would grant more than the page offers. The owner token and the commands
are bound by neither list. Tickets and keys are held in memory alone, as their SHA-256, so
a server that starts again knows none of them, and they are compared in constant time.

The page is served, a ticket is exchanged and a key is honored only for a browser on this
computer: the peer is a loopback address, no proxy passed the request on, and the request
names the server by a loopback name with the server's own port in `Host`. The last holds
off a page of another site whose name was made to resolve to this computer. A change has to
come from the server's own page besides, which the browser says in `Origin`. The key is a
bearer token and never a cookie: a cookie belongs to a host and not to a port, so a browser
would send it to any other program that listens on this computer.

A browser can be started with the page's address, and Linux shows every account with what a
program was started. So a ticket is exchanged only for the account that the server runs under,
where the system says whose program is at the other end of the connection (`_account_of`).

A file of a download is saved by the browser itself, which cannot send the key with a link. So
the script asks for a **pass** (`POST .../downloads/<number>/pass`, one of the changes): 32 random
bytes that are good once, for a minute and for this one file. It stands in the address of a link
(`/v1/page/download/<pass>`) and is all that this address asks for. A pass is held as the tickets
are, and the log is written without it.

No answer carries a header that lets a page of another origin read it, and every answer
to the page carries `HEADERS`.
"""

from __future__ import annotations

import contextlib
import hashlib
import hmac
import http.client
import importlib.resources
import ipaddress
import json
import math
import os
import re
import secrets
import select
import shutil
import socket
import struct
import subprocess
import threading
import time
from dataclasses import dataclass
from datetime import date
from pathlib import Path
from typing import Any, BinaryIO, Callable, Iterable
from urllib.parse import parse_qs, urlencode

from jobos import autostart, paths, programs, ring
from jobos.server import clock, play, timeline
from jobos.server.refused import Refused

TICKET_SECONDS = 120
"""How long a ticket can be exchanged."""

HOLDS, LOOK = 10, 0.05
"""For how many seconds an answer waits until a ticket is used, and how often it is looked (`hold`).
A browser that runs already signs in within a second or two."""

KEY_SECONDS = 12 * 3600
"""How long a page key is honored: a working day. The page says how to get a new one."""

PASS_SECONDS = 60
"""How long a browser can fetch a file with a pass. The page's script uses it at once."""

DOWNLOAD = "/v1/page/download/"
"""The address of a file that a browser saves, before the pass."""

ASK_SECONDS = 5.0
"""How long the running server has to answer `jobos server page`."""

LAUNCHED_SECONDS = 5.0
"""How long `show` waits at most for the end of one of `_LAUNCHERS`. One that goes on for longer has
become the browser itself. `webbrowser` waits as long for a Firefox."""

_LAUNCHERS = ("xdg-open",), ("gio", "open", "--"), ("x-www-browser",)
"""What `webbrowser` opens an address with on a desktop of Linux and does not wait for, each as the
words that stand before the address."""

READS = tuple(re.compile(pattern) for pattern in (
    r"/v1/owner/jobs",
    r"/v1/owner/clients",
    r"/v1/owner/jobs/[^/]+/timeline",
    r"/v1/owner/jobs/[^/]+/frame",
    r"/v1/owner/jobs/[^/]+/play",
    r"/v1/owner/jobs/[^/]+/meetings",
    r"/v1/owner/jobs/[^/]+/meetings/[^/]+",
    r"/v1/owner/jobs/[^/]+/record",
    r"/v1/owner/jobs/[^/]+/tasks",
    r"/v1/owner/jobs/[^/]+/tasks/[^/]+",
    r"/v1/owner/jobs/[^/]+/reader",
    r"/v1/owner/jobs/[^/]+/search",
    r"/v1/owner/jobs/[^/]+/text",
    r"/v1/owner/jobs/[^/]+/changes",
    r"/v1/owner/jobs/[^/]+/settings",
    r"/v1/owner/jobs/[^/]+/variables",
    r"/v1/owner/jobs/[^/]+/usage",
    r"/v1/owner/jobs/[^/]+/front",
    r"/v1/owner/jobs/[^/]+/pieces",
    r"/v1/owner/jobs/[^/]+/said",
    r"/v1/owner/jobs/[^/]+/activity",
    r"/v1/owner/jobs/[^/]+/statements",
    r"/v1/owner/jobs/[^/]+/statements/[^/]+",
    r"/v1/owner/jobs/[^/]+/statements/[^/]+/source",
    r"/v1/owner/jobs/[^/]+/downloads",
    r"/v1/owner/jobs/[^/]+/work",
    r"/v1/owner/jobs/[^/]+/work/hours",
    r"/v1/owner/jobs/[^/]+/work/piece",
    r"/v1/owner/jobs/[^/]+/reads",
    r"/v1/owner/jobs/[^/]+/questions",
    r"/v1/owner/jobs/[^/]+/bot",
    r"/v1/owner/jobs/[^/]+/autopilot/workstreams",
    r"/v1/owner/jobs/[^/]+/autopilot/view",
))
"""What a page key may ask, each with `GET`: the jobs, the paired computers, a job's
timeline, the screen at a moment, a recording to play, a job's meetings and one meeting's
transcript, the record that an agent wrote of a meeting or of a day, and no other note of the job, a
job's tasks and one task, the state of a job's readers, when words stood on a
job's screens, how far these are read, what was changed of a job, its settings, the variables
of a job without their values, what the models of a job's agent took, what a stretch has to play,
when words were said in its meetings, what stood on its screens in a stretch of time, the
statements of a job's memory, its downloads, what its days went to, what agents have read of it, the
questions to its agent, its workstreams, what its autopilot is at, and its bot in Telegram with the
people on it. This is the whole list, and the one place where it is held."""


@dataclass(frozen=True)
class Change:
    """One request that a page key may make with `POST`, and the body that it may send there."""

    path: re.Pattern
    keys: tuple[str, ...]               # the keys that the body may have
    exactly: tuple[dict, ...] = ()      # the bodies that are taken, where no other one is
    most: int = 64 * 1024               # how many bytes the body may have


CHANGES = (
    Change(re.compile(r"/v1/owner/jobs/[^/]+/tasks/[^/]+/close"), ("why",),
           ({"why": "dismissed"}, {"why": "done"})),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/tasks/[^/]+/mine"), (), ({},)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/tasks/[^/]+/wait"), ("whom",)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/tasks/[^/]+/same"), ("as",)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/tasks/[^/]+/ask"), ("word",)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/tasks/[^/]+/wrong"), (), ({},)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/tasks/[^/]+/chat"), ("follow",)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/drafts/forget"), ("task", "all")),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/settings"), ("revision", "settings")),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/variables"),
           ("environment", "name", "value", "description", "revision"), most=96 * 1024),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/variables/remove"),
           ("environment", "name", "revision")),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/variables/value"), ("environment", "name")),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/statements/accept"), ("ids",)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/statements/[^/]+/correct"),
           ("text", "whose", "kind")),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/statements/[^/]+/(withdraw|restore)"), (), ({},)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/downloads"),
           ("from", "to", "clients", "request", "dry")),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/downloads/[^/]+/cancel"), (), ({},)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/downloads/[^/]+/delete"), (), ({},)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/downloads/[^/]+/pass"), ("file",)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/work/set"),
           ("piece", "title", "counts", "day", "sentence")),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/work/join"), ("piece", "into")),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/work/put"),
           ("times", "piece", "title", "out", "again", "sentence")),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/reads/clear"), (), ({},)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/questions"), ("question",)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/questions/stop"), ("number",)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/bot/connect"), ("token",)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/bot/wrote"), (), ({},)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/bot/owner"), ("number",)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/bot/cancel"), (), ({},)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/bot/role"), ("number", "role")),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/bot/disconnect"), (), ({},)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/autopilot/work"), ("task", "words")),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/autopilot/answer"), ("turn", "words")),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/autopilot/stop"), ("turn",)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/autopilot/first"), ("task",)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/autopilot/keep"), ("task",)),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/autopilot/rank"), ("task", "urgency", "size")),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/autopilot/workstreams/move"),
           ("task", "to", "new")),
    Change(re.compile(r"/v1/owner/jobs/[^/]+/autopilot/workstreams/title"),
           ("workstream", "title")),
)
"""What a page key that may change something can ask, each with `POST`: a task is dismissed, is
done, is made the person's own or waits for somebody, a reply to it is asked for or is called wrong,
the words of replies are forgotten, the person says which messages of its chat are meant for them,
settings of a job are set or cleared, a variable of a job is set or removed, statements of its
memory are accepted, corrected, withdrawn and brought back, a download is asked for, canceled or
deleted, and the list of what agents have read is cleared. No statement is added there and none
removed. The pieces of work of a job are changed, joined and taken apart, and time is put into them
and out of them. A task is moved into another workstream, and a workstream gets another title. Who
does so is the person: no body here may name a writer, and what an agent calls the time of a day is
not taken from the page. The value of a variable and the pass for a file are asked for here too,
although they change nothing: a key that only looks is given to a page which others see, and is
given no value and no file. So is a question to the job's agent, which takes from the person's plan,
and its end. A task is handed to that agent, what it asks is answered and its turn is stopped, and
what waits for it gets another place or is taken away. It works with every tool that it has, so the
records refuse whatever gives it work until the person has switched that on with a command
(`jobos.server.autopilot`). A bot in Telegram is connected and taken away, and its people get their
roles. No answer has its token. This is the whole list, and the one place where it is held. An
address or a body that is not here is refused."""

HEADERS = {
    # What the page shows is recorded screens and what was said. No browser and no program
    # between it and the server is to keep a copy.
    "Cache-Control": "no-store",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    # The page loads its own files and nothing else, shows pictures and recordings that its
    # script holds in memory, and is not shown inside another page.
    "Content-Security-Policy": "default-src 'self'; img-src 'self' blob:; "
                               "media-src 'self' blob:; frame-ancestors 'none'",
}
"""What every answer to the page carries."""

FILES = {
    "/": ("index.html", "text/html; charset=utf-8"),
    "/page/page.css": ("page.css", "text/css; charset=utf-8"),
    "/page/page.js": ("page.js", "text/javascript; charset=utf-8"),
    "/page/common.js": ("common.js", "text/javascript; charset=utf-8"),
    "/page/clock.js": ("clock.js", "text/javascript; charset=utf-8"),
    "/page/timeline.js": ("timeline.js", "text/javascript; charset=utf-8"),
    "/page/search.js": ("search.js", "text/javascript; charset=utf-8"),
    "/page/search.css": ("search.css", "text/css; charset=utf-8"),
    "/page/tasks.js": ("tasks.js", "text/javascript; charset=utf-8"),
    "/page/variables.js": ("variables.js", "text/javascript; charset=utf-8"),
    "/page/variables.css": ("variables.css", "text/css; charset=utf-8"),
    "/page/usage.js": ("usage.js", "text/javascript; charset=utf-8"),
    "/page/usage.css": ("usage.css", "text/css; charset=utf-8"),
    "/page/settings.js": ("settings.js", "text/javascript; charset=utf-8"),
    "/page/computers.js": ("computers.js", "text/javascript; charset=utf-8"),
    "/page/computers.css": ("computers.css", "text/css; charset=utf-8"),
    "/page/stretch.js": ("stretch.js", "text/javascript; charset=utf-8"),
    "/page/front.js": ("front.js", "text/javascript; charset=utf-8"),
    "/page/front.css": ("front.css", "text/css; charset=utf-8"),
    "/page/memory.js": ("memory.js", "text/javascript; charset=utf-8"),
    "/page/memory.css": ("memory.css", "text/css; charset=utf-8"),
    "/page/downloads.js": ("downloads.js", "text/javascript; charset=utf-8"),
    "/page/downloads.css": ("downloads.css", "text/css; charset=utf-8"),
    "/page/work.js": ("work.js", "text/javascript; charset=utf-8"),
    "/page/work.css": ("work.css", "text/css; charset=utf-8"),
    "/page/reads.js": ("reads.js", "text/javascript; charset=utf-8"),
    "/page/reads.css": ("reads.css", "text/css; charset=utf-8"),
    "/page/records.css": ("records.css", "text/css; charset=utf-8"),
    "/page/records.js": ("records.js", "text/javascript; charset=utf-8"),
    "/page/ask.js": ("ask.js", "text/javascript; charset=utf-8"),
    "/page/ask.css": ("ask.css", "text/css; charset=utf-8"),
    "/page/answer.js": ("answer.js", "text/javascript; charset=utf-8"),
    "/page/agent.js": ("agent.js", "text/javascript; charset=utf-8"),
    "/page/autopilot.js": ("autopilot.js", "text/javascript; charset=utf-8"),
    "/page/autopilot.css": ("autopilot.css", "text/css; charset=utf-8"),
    "/page/turns.js": ("turns.js", "text/javascript; charset=utf-8"),
    "/page/telegram.js": ("telegram.js", "text/javascript; charset=utf-8"),
    "/page/telegram.css": ("telegram.css", "text/css; charset=utf-8"),
}
"""The page's own addresses: the file behind each, and the kind it is sent as."""

_BLOCK = 256 * 1024


def file(name: str) -> bytes:
    """One of the page's files, as it is installed now. It is read as a resource of the
    package and not by a path beside this module, so that it is found however the package is
    installed."""
    held = importlib.resources.files("jobos.server").joinpath("pagefiles")
    return held.joinpath(name).read_bytes()


def load() -> dict[str, bytes]:
    """The page's files by their names, all read now. `run.serve` calls this when the server
    starts, and the server answers with what it gives from then on (`route`). An update
    replaces the installed files under a server that runs, and the newer page expects answers
    that the older server does not give: it can then show every recorded day as empty.

    A file that cannot be read is left out, and a request for it looks for it again. A server
    is there to take recordings, and a damaged page does not keep it from starting.

    A new file of the page needs a line in `FILES`, or it is not served. A script is sent as
    `text/javascript`, because a browser runs no module that is sent as anything else. The
    file is installed with the others, since `pyproject.toml` names their directory.
    """
    found = {}
    for name, _ in FILES.values():
        try:
            found[name] = file(name)
        except OSError:
            pass        # a request that cannot read it either says why in the log
    return found


class Access:
    """The tickets and page keys of one server, each with the moment until which it is
    good and with whether it only reads, and the passes, each with the file that it is for. Kept in
    memory alone, and as digests: what is held here signs nobody in."""

    def __init__(self, clock: Callable[[], float] = time.time):
        self.clock = clock
        self._lock = threading.Lock()
        self._tickets: dict[bytes, tuple[float, bool]] = {}
        self._keys: dict[bytes, tuple[float, bool]] = {}
        self._passes: dict[bytes, tuple[float, tuple[str, int, int]]] = {}

    def ticket(self, read_only: bool = False) -> str:
        """A new ticket. With `read_only` the key that it is exchanged for changes nothing."""
        ticket = secrets.token_urlsafe(32)
        with self._lock:
            self._forget()
            self._tickets[_digest(ticket)] = self.clock() + TICKET_SECONDS, read_only
        return ticket

    def exchange(self, ticket: str) -> str | None:
        """A new page key for a ticket that is good, which is used up by it. None for
        anything else."""
        with self._lock:
            self._forget()
            held = _held(self._tickets, ticket)
            if held is None:
                return None
            _, read_only = self._tickets.pop(held)
            key = secrets.token_urlsafe(32)
            self._keys[_digest(key)] = self.clock() + KEY_SECONDS, read_only
        return key

    def unused(self, until: float) -> float | None:
        """Until when a ticket is good that may change something, was made before the moment `until`
        and is not used. Of several it is the one that is good for the longest. None where there is
        no such ticket."""
        with self._lock:
            self._forget()
            return max((good for good, read_only in self._tickets.values()
                        if not read_only and good - TICKET_SECONDS < until), default=None)

    def holds(self, key: str) -> bool:
        """Whether `key` is a page key that is good now."""
        with self._lock:
            self._forget()
            return _held(self._keys, key) is not None

    def may_change(self, key: str) -> bool:
        """Whether `key` is a page key that is good now and may change something."""
        with self._lock:
            self._forget()
            held = _held(self._keys, key)
            return held is not None and not self._keys[held][1]

    def pass_for(self, file: tuple[str, int, int]) -> str:
        """A new pass for a file: the job, the number of the download and that of the file."""
        given = secrets.token_urlsafe(32)
        with self._lock:
            self._forget()
            self._passes[_digest(given)] = self.clock() + PASS_SECONDS, file
        return given

    def passed(self, given: str) -> tuple[str, int, int] | None:
        """The file that a pass is for, which is used up by it. None for anything else."""
        with self._lock:
            self._forget()
            held = _held(self._passes, given)
            return None if held is None else self._passes.pop(held)[1]

    def _forget(self) -> None:
        now = self.clock()
        for kept in (self._tickets, self._keys, self._passes):
            for digest in [digest for digest, (until, _) in kept.items() if until < now]:
                del kept[digest]


def _digest(secret: str) -> bytes:
    return hashlib.sha256(secret.encode("utf-8")).digest()


def _held(digests: Iterable[bytes], secret: str) -> bytes | None:
    """The digest among `digests` that is the one of `secret`. Every one of them is
    compared, each in constant time, so that how long this takes says nothing of them."""
    presented, found = _digest(secret), None
    for digest in digests:
        if hmac.compare_digest(digest, presented):
            found = digest
    return found


def reads(method: str, path: str) -> bool:
    """Whether a page key may make this request."""
    return method == "GET" and any(pattern.fullmatch(path) for pattern in READS)


_SHOWS = re.compile("/v1/owner/jobs/([^/]+)/(?:(frame|play|activity|search|front|now|"
                    "work(?:/(?:piece|names|set|join|put))?)|downloads/([1-9][0-9]{0,17})/pass)")
"""The owner's requests whose answer can have a picture of a screen or words that stood on one, and
two that lead there: `now` has the recording of this moment brought, and `pass` opens a download."""

_GOES_ON = {"frame": timeline.BEHIND_SECONDS, "play": ring.PERIOD + 2 * ring.LATE_SECONDS}
"""For how many seconds after the moment that is asked for the answer can still show the screen: the
picture can be the first one behind it, and a film can begin behind it and goes on to its end."""


def hold(handler, path: str, query: str) -> None:
    """Have a request with the owner token wait while its answer could show a sign-in to somebody
    who may not have it.

    The address with a ticket stands in the browser until the page is there, and a picture of that
    second shows it. An agent that read it there could sign itself in, change what only the person
    may change, and say yes to its own steps. A ticket that is used is worth nothing any more. So
    whatever can show the screen after a ticket was made waits until that one is used. Where it is
    not within `HOLDS`, or the server ends, the request is refused, and can be made again later. A
    ticket that only reads gives an agent nothing that it does not have, and holds nothing up.

    No page key waits, so one that only reads can show an unused ticket where the recording of those
    seconds arrives before the ticket is used.
    """
    service, ends = handler.service, time.monotonic() + HOLDS
    if service.page.unused(math.inf) is None:
        return
    until = _shows(handler, path, query)
    if until is None:
        return
    while (good := service.page.unused(until)) is not None:
        if time.monotonic() >= ends or service.stopping.wait(LOOK):
            left = max(1, math.ceil(good - service.page.clock()))
            raise Refused(
                409, "page_opens", "JobOS's page is being opened in the browser, with a sign-in in "
                "its address that is for the person alone. Until the browser is signed in, nothing "
                "is given of what is on the screen from that moment on. Tell the person so now, "
                "and do not wait for it: once the page is open, or in "
                f"{left} second{'' if left == 1 else 's'}, this can be asked again.")


def _shows(handler, path: str, query: str) -> float | None:
    """Up to which moment the answer to a request can show a screen, and None where it shows none. A
    film is named by the second in which it begins, so what it shows can be up to a second younger
    than its moment in the records. A request that names no moment, or none that can be read, is
    taken for one that goes up to now."""
    match = _SHOWS.fullmatch(path)
    if not match:
        return None
    job, what, download = match.groups()
    if download:
        return handler.service.downloads.entry(job, int(download))["last"] + 1
    asked = parse_qs(query)
    with contextlib.suppress(KeyError, ValueError):
        if what in _GOES_ON:
            return timeline.moment(asked["at"][0]) + _GOES_ON[what] + 1
        if what in ("activity", "search", "front"):
            return timeline.moment(asked["end"][0]) + 1
        if what == "work":
            day = date.fromisoformat(asked["day"][0])
            return clock.of(handler.service.store, job).day(day)[1] + 1
    return math.inf


def is_local(peer: str, forwarded: bool, host: str | None, port: int) -> bool:
    """Whether a request is one of a browser on this computer that asked this server by a
    loopback name. `peer` is the address it came from, `forwarded` whether a proxy says it
    passed it on, `host` its `Host` header and `port` the port this server listens on.

    The first two are the owner's rule (`Service.owner`). The name is asked for besides,
    because a browser sends a page's requests to whatever address the page's name
    resolves to: under a name of its own, a page of another site could otherwise ask
    this server as if it were this server's page.
    """
    try:
        loopback = ipaddress.ip_address(peer).is_loopback
    except ValueError:
        loopback = False
    names = {f"{name}:{port}" for name in ("127.0.0.1", "localhost", "[::1]")}
    return loopback and not forwarded and (host or "").lower() in names


def local(peer: str, forwarded: bool, host: str | None, port: int) -> None:
    """Refuse a request that is not one of a browser on this computer (`is_local`)."""
    if not is_local(peer, forwarded, host, port):
        raise _app().Refusal(403, "page_is_local", "the page is served to a browser on this "
                             "computer only, under the address that `jobos server page` prints")


_ORIGIN = re.compile(r"([a-z][a-z0-9+.-]*)://(\[[0-9a-f:.]+\]|[a-z0-9._-]+)(?::([0-9]{1,5}))?")
_PORTS = {"http": 80, "https": 443}


def origin(text: str) -> tuple[str, str, int] | None:
    """The scheme, the host and the port of an origin, such as `http://127.0.0.1:8760`, in the
    form in which two of them are compared: in lower case, and with the port that the scheme
    stands for where none is written, because a browser leaves that one out. None for a text that
    is no origin, as `null` is, which a browser sends for a page that has none."""
    found = _ORIGIN.fullmatch(text.lower())
    port = found and (found[3] or _PORTS.get(found[1]))
    return (found[1], found[2], int(port)) if port else None


def _app():
    # The listener imports this module, so it is looked up when it is needed.
    from jobos.server import app
    return app


def _account_of(connection: socket.socket) -> int | None:
    """The number of the account whose program has the other end of a connection on this computer,
    None where that is not known. Linux has it for every socket, in two files that every account
    can read. macOS and Windows have no such file.

    It is -1 where the program has closed its end already. Linux names the administrator there, and
    no number of the socket (the tenth column). Raises `ConnectionAbortedError` for a connection
    that is no more, so that the request ends as any other whose peer went away."""
    try:
        ends = connection.getpeername()[:2], connection.getsockname()[:2]
    except OSError as error:
        raise ConnectionAbortedError(*error.args) from None
    # A browser can reach an address of IPv4 through a socket of IPv6, which is in the second file.
    for path, before in (("/proc/net/tcp", b""), ("/proc/net/tcp6", bytes(10) + b"\xff\xff")):
        written = [_written(before + socket.inet_aton(address), port) for address, port in ends]
        with contextlib.suppress(OSError), open(path, encoding="ascii") as sockets:
            for row in map(str.split, sockets):
                if row[1:3] == written:
                    return int(row[7]) if row[9] != "0" else -1
    return None


def _written(address: bytes, port: int) -> str:
    """An end of a connection as Linux writes it into those files: four bytes at a time as a number
    of its processor."""
    numbers = struct.iter_unpack("=I", address)
    return "".join(f"{number:08X}" for number, in numbers) + f":{port:04X}"


def _of_the_owner(handler) -> None:
    """Refuse a request that a program of another account makes. The administrator's is let through:
    that account can read the owner token, and a tunnel can end in a program of it."""
    account = _account_of(handler.connection)
    if account is not None and account not in (0, os.geteuid()):
        raise Refused(403, "another_account", "this browser runs under another account of this "
                                              "computer than the JobOS server, which opens its "
                                              "page for its own account alone. The address is "
                                              "still good there")


def _local(handler, forwarded: bool | None = None) -> None:
    if forwarded is None:
        forwarded = any(handler.headers.get(name) for name in ("Forwarded", "X-Forwarded-For"))
    local(handler.client_address[0], forwarded, handler.headers.get("Host"),
          handler.server.server_address[1])


# What the listener hands over. `handler` is the listener's handler of one request. Each
# of these marks the request as the page's, and the listener then has `send` answer it.

def admits(handler, method: str, path: str, forwarded: bool) -> bool:
    """Whether a request to one of the owner's addresses comes with a page key and is let
    through for it. False for a request without one, which is then the owner's to make
    or nobody's. A request that does come with a page key and is not one the key allows
    is refused here, so that a key never reaches anything but its lists.

    The checks stand in their order, and the first that fails answers. A read is asked for
    nothing more than that it came from this computer. A change that is let through leaves its
    body in `handler.sent`, where `Handler._json` finds it, so that the request works with the
    very body that was checked, and `handler.way` says that the page made it.
    """
    access = handler.service.page
    bearer = _app()._bearer(handler.headers.get("Authorization"))
    if not access.holds(bearer):
        return False
    handler.of_page = True
    _local(handler, forwarded)
    if reads(method, path):
        return True
    entry = next((entry for entry in CHANGES if entry.path.fullmatch(path)), None)
    if method != "POST" or entry is None:
        raise Refused(403, "page_reads", "a page key opens what the page shows and changes, and "
                                         "nothing else")
    if not access.may_change(bearer):
        raise Refused(403, "read_only", "this browser was signed in with `jobos server page "
                                        "--read-only`, which changes nothing")
    # `Host` is a loopback name with the server's own port here, which `_local` has seen to.
    if origin(handler.headers.get("Origin") or "") != origin(f"http://{handler.headers['Host']}"):
        raise Refused(403, "other_origin", "a change is taken from the server's own page only")
    handler.sent = _allowed(entry, handler._json(entry.most))
    handler.way = "page"
    return True


def _allowed(entry: Change, body: dict) -> dict:
    """The body of a change from the page, which is refused where its entry does not allow it."""
    others = sorted(set(body) - set(entry.keys))
    if entry.exactly and body not in entry.exactly:
        bodies = " or ".join(f"`{json.dumps(one)}`" for one in entry.exactly)
        takes = f"{bodies} and nothing else"
    elif others:
        takes = f"{', '.join(entry.keys)} and not: {', '.join(others)}"
    else:
        return body
    raise Refused(403, "page_sends", f"from the page this request takes {takes}")


def ticket(handler) -> dict:
    """The owner's request for a ticket: without a body, as an older command sends it, for a key
    that may change something, or with `{"read_only": true}` for one that changes nothing. A body
    that says something else is refused, so that a word that is spelled wrong is noticed and gives
    no key that can do more than was meant.
    """
    handler.of_page = True
    body = handler._json()
    read_only = body.pop("read_only", False)
    if body or not isinstance(read_only, bool):
        raise Refused(400, "bad_request", "a ticket is asked for without a body, or with "
                                          "read_only, which is true or false, and nothing else")
    return {"ticket": handler.service.page.ticket(read_only), "expires_in": TICKET_SECONDS}


def played(handler, job: str, query: dict[str, list[str]]) -> "Answer":
    """`GET /v1/owner/jobs/<job>/play?at=...`: the picture recording that holds the moment
    `at`, with its sound, as an MP4 file (`jobos.server.play`). `client`, once or more,
    names the pairings to look in, as for `frame`.

    Three headers say where the file lies in time: `X-JobOS-Start` and `X-JobOS-End`, when
    it begins and ends in seconds since 1970, and `X-JobOS-At`, the second of the file at
    which the moment asked for lies.
    """
    handler.of_page = True
    service = handler.service
    service.store.job(job)
    at = _app()._number(query, "at")
    if at is None:
        raise _app().Refusal(400, "bad_query",
                             "at, the moment in seconds since 1970, is required")
    made = play.recording(service.store, service.archive, job, at, query.get("client"),
                          service.ffmpeg, gone=lambda: _gone(handler.connection))
    return Answer("video/mp4", path=made.path, headers={
        "X-JobOS-Start": str(made.start), "X-JobOS-End": f"{made.start + made.seconds:.3f}",
        "X-JobOS-At": f"{made.at:.3f}"})


def route(handler, method: str, path: str) -> tuple[int, Any] | None:
    """Answer a request to one of the page's own addresses; None for any other request."""
    if (method, path) == ("POST", "/v1/page/session"):
        handler.of_page = True
        _local(handler)
        _of_the_owner(handler)
        key = handler.service.page.exchange(str(handler._json().get("ticket", "")))
        if key is None:
            raise _app().Refusal(403, "bad_ticket", "this ticket is unknown, used or older "
                                 "than two minutes; get a new one with: jobos server page")
        # Whether an entry starts the server at login decides which command the page names once the
        # server does not answer, and then it cannot be asked any more.
        return 201, {"key": key, "expires_in": KEY_SECONDS,
                     "changes": handler.service.page.may_change(key),
                     "at_login": autostart.has_entry("server")}
    if method == "GET" and path in FILES:
        handler.of_page = True
        _local(handler)
        name, kind = FILES[path]
        held = handler.service.page_files.get(name)
        return 200, Answer(kind, file(name) if held is None else held)
    if method == "GET" and path.startswith(DOWNLOAD):
        handler.of_page = True
        _local(handler)
        asked = handler.service.page.passed(path.removeprefix(DOWNLOAD))
        found = asked and handler.service.downloads.opened(*asked)
        if not found:
            raise Refused(403, "bad_pass", "this way to the file was used, or is older than a "
                                           "minute: press Save again")
        opened, name = found
        return 200, Answer("video/mp4", opened=opened, headers={
            "Content-Disposition": f'attachment; filename="{name}"'})
    return None


def _gone(connection: socket.socket) -> bool:
    """Whether the peer has closed the connection a request came over. A connection that
    has nothing to read is open. So is one whose peer has sent its next request, and
    that such a peer leaves afterward is not seen here: what is made for it is made to
    the end, and thrown away when it cannot be sent."""
    try:
        readable, _, _ = select.select([connection], [], [], 0)
        return bool(readable) and connection.recv(1, socket.MSG_PEEK) == b""
    except (OSError, ValueError):
        return True


class Answer:
    """An answer that is neither JSON nor a picture: its kind, the headers it adds, and
    its body. The body is `data`, or the file at `path`, which is removed once it is sent
    or cannot be, or a file that is `opened` already, which is closed then and stays."""

    def __init__(self, kind: str, data: bytes = b"", path: Path | None = None,
                 headers: dict[str, str] | None = None, opened: BinaryIO | None = None):
        self.kind, self.data, self.path = kind, data, path
        self.headers, self.opened = headers or {}, opened


def send(handler, status: int, body: Any) -> None:
    """Send the answer to a request of the page, with `HEADERS`. `body` is what the
    listener answers with: a JSON object, a JPEG, or an `Answer`.

    A file is sent piece by piece and never held whole. A peer that goes away while it is
    sent ends the sending and nothing else.
    """
    more: dict[str, str] = {}
    path = source = None
    if isinstance(body, Answer):
        kind, data, path, more = body.kind, body.data, body.path, body.headers
        source = body.opened
    elif isinstance(body, bytes):
        kind, data = "image/jpeg", body
    else:
        kind, data = "application/json", json.dumps(body).encode("utf-8")
    try:
        if path is not None:
            try:
                source = open(path, "rb")
            except FileNotFoundError:
                # A server that ends removes what was made to be played (`play.stop`).
                handler.close_connection = True
                return
        size = os.fstat(source.fileno()).st_size if source is not None else len(data)
        handler.send_response(status)
        handler.send_header("Content-Type", kind)
        handler.send_header("Content-Length", str(size))
        for name, value in {**HEADERS, **more}.items():
            handler.send_header(name, value)
        if handler.close_connection:
            handler.send_header("Connection", "close")
        try:
            handler.end_headers()
            if source is not None:
                shutil.copyfileobj(source, handler.wfile, _BLOCK)
            else:
                handler.wfile.write(data)
        except OSError:
            handler.close_connection = True
            return
    finally:
        if source is not None:
            source.close()
        if path is not None:
            play.remove(path)
    if handler._unread:
        handler._take_the_rest()


def show(dirs: paths.Dirs, read_only: bool = False, browser: bool = True,
         **words: object) -> tuple[str, bool]:
    """Have this computer's browser open the page of the server that runs here, signed in
    (`address`), at what `words` name: the `job`, the `view`, the `day`, the `client` and the
    moment `at`, as the page writes them into its own address. Returns the address and whether a
    browser was started with it. Without `browser` none is.

    Raises `ValueError` with a sentence where no server runs here, and as `address` does."""
    from jobos.server import run, running

    found = running.find(dirs)
    if found is None:
        raise ValueError("no server runs on this computer; start it with: "
                         f"{autostart.start_with('server')}")
    there = address(running.reach(found.get("host")), found["port"], run.owner_token(dirs),
                    read_only)
    if words:
        there += f"&{urlencode(words)}"
    if not browser:
        return there, False
    with _no_terminal(), programs.as_the_person():
        return there, _start_a_browser(there)


def _start_a_browser(there: str) -> bool:
    """Hand the address to this computer's browser, and say whether one took it."""
    import webbrowser

    # The first question has `webbrowser` look for the browsers of this computer. Where TERM is set
    # it takes one for a terminal too, such as `lynx`. That one ends here at once and without a
    # failure, because it has no terminal.
    term = os.environ.pop("TERM", None)
    try:
        for words in _LAUNCHERS:
            with contextlib.suppress(webbrowser.Error):     # `webbrowser` has no use for it here
                webbrowser.get(words[0])
                webbrowser.register(words[0], None, _Launcher(words))
    finally:
        if term is not None:
            os.environ["TERM"] = term
    return webbrowser.open(there)


class _Launcher:
    """One of `_LAUNCHERS` in the place of what `webbrowser` has for it. That one says that a
    browser was started as soon as the program runs. The program ends with a failure where it finds
    no browser, as from a shell that does not know where the desktop has its applications. After a
    failure `webbrowser` goes on to the next one."""

    def __init__(self, words: tuple[str, ...]):
        self._words = words

    def open(self, there: str, *_: object) -> bool:
        try:
            started = subprocess.Popen([*self._words, there], start_new_session=True,
                                       **programs.quiet())
            return started.wait(LAUNCHED_SECONDS) == 0
        except subprocess.TimeoutExpired:
            return True
        except OSError:
            return False


@contextlib.contextmanager
def _no_terminal():
    """What is started in here can neither read nor write in the terminal of this command. On GNOME
    a browser keeps that terminal for its output, and one of its warnings would stand in the middle
    of what the setup asks next.

    A service, or a program without a console, can lack each of its three streams. One that cannot
    be copied is left as it is, and no failure in here keeps the browser from being started."""
    nowhere: list[int] = []
    own: dict[int, int] = {}
    with contextlib.suppress(OSError):
        # The first of these take the numbers of streams that are closed. A copy would take them
        # otherwise, and be lost when that number is led away.
        while not nowhere or nowhere[-1] < 3:
            nowhere.append(os.open(os.devnull, os.O_RDWR))
        for number in range(3):
            with contextlib.suppress(OSError):
                own[number] = os.dup(number)
                os.dup2(nowhere[-1], number)
    try:
        yield
    finally:
        for number, kept in own.items():
            with contextlib.suppress(OSError):
                os.dup2(kept, number)
        for one in (*nowhere, *own.values()):
            os.close(one)


def address(host: str, port: int, owner_token: str, read_only: bool = False) -> str:
    """The address that signs a browser in to the page of the server that listens on this
    computer at `host` and `port`: the page's address with a new ticket after the `#`. With
    `read_only` that browser changes nothing. A server from before there were two kinds of keys
    does not read the word, and each of its keys changes nothing.

    The ticket is asked for with `owner_token`. So what answers at the address first has to
    show that it holds that token, and is sent nothing where it does not: another program
    may listen where the server did.

    Raises `ValueError` with a sentence then, and when the server gives no ticket.
    """
    # The listener imports this module, so the one that asks is looked up when it is needed.
    from jobos.server import running

    connection = running.connected(host, port, owner_token, ASK_SECONDS)
    if connection is None:
        raise ValueError(running.no_proof(host, port))
    try:
        connection.request("POST", "/v1/owner/page-ticket",
                           json.dumps({"read_only": True}) if read_only else None,
                           {"Authorization": f"Bearer {owner_token}"})
        response = connection.getresponse()
        answer = json.loads(response.read())
    except (OSError, http.client.HTTPException, ValueError):
        raise ValueError(f"the server at {host}:{port} did not answer the request for a "
                         "ticket") from None
    finally:
        connection.close()
    if response.status != 201 or not isinstance(answer, dict) or not answer.get("ticket"):
        said = answer.get("message") if isinstance(answer, dict) else None
        raise ValueError(f"the server at {host}:{port} gives no ticket for the page: "
                         f"{said or f'it answered {response.status}'}")
    return f"http://{f'[{host}]' if ':' in host else host}:{port}/#ticket={answer['ticket']}"
