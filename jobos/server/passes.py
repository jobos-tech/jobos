"""Passes that installed packages add to the server.

A pass is work that the running server has done with the recordings beside what it does by
itself. A Python package adds one by naming it in the entry-point group `jobos.passes`, in its
`pyproject.toml` for one:

    [project.entry-points."jobos.passes"]
    minutes = "jobos_pass_minutes:Minutes"

The setting `passes` in `server.json` says which passes run. It is an object whose keys are
the names of entries, and the value of each is an object of options that belongs to that pass
alone:

    {"passes": {"minutes": {"every": 60}}}

The entry's object is called with one argument, a `Context`, and returns the pass, which has a
method `run`. The context is everything that JobOS promises a pass: the package needs to import
nothing of JobOS, and the rest of JobOS can change under one that does.

The code of an installed package runs with the server's rights, so it is the person's setting
that makes it run and not its presence. The group is read as that of the engines is
(`jobos.server.engines`): from the metadata of the installed packages, which imports none of
them, and once, when the server starts. A name that is registered more than once is used from
no package. This interface may change until JobOS has a first release.

The server gives each pass a thread of its own, in which it is imported, made and run
(`Runner`). A pass that is broken costs a sentence in the server's log, and not the server.

`registered` says what there is, and `listed` which of it the settings name. `start` starts
the passes, and `join` waits for them to end.
"""

from __future__ import annotations

import copy
import functools
import http.client
import json
import logging
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Collection
from urllib.parse import urlsplit

from jobos import entrypoints, files, programs
from jobos.server import engines, timeline
from jobos.server.archive import Archive, ArchiveError
from jobos.server.store import Client, Store, bad_slug

log = logging.getLogger("jobos.server.passes")

GROUP = "jobos.passes"
"""The entry-point group in which an installed package names its passes."""

PAUSE = 5.0
"""Seconds from a run that failed to the next one. Each failure that follows in a row doubles
them."""

PAUSE_MOST = 300.0
"""The most seconds that such a pause takes."""

LASTED = 600.0
"""A run that lasted this many seconds was a good one: when it fails, the pauses begin anew."""

REQUEST_SECONDS = 30.0
"""How long the server has to answer a request of a pass, once it has shown that it holds the
owner token."""


class RequestError(Exception):
    """A request of a pass that got no answer. `code` is a stable word for why."""

    def __init__(self, code: str, message: str):
        super().__init__(message)
        self.code = code


class Context:
    """What a pass is given when it is made.

    `name` is the name of its entry, and `options` the object that the setting `passes` holds
    under that name: a copy, which the pass may change. `log` is a logger of the pass's own
    below the server's. `directory` is a directory for the pass alone under the server's data
    directory. It is made here, closed to other accounts where the system has such a mode,
    and JobOS never reads, writes or deletes anything in it.

    `request` makes the requests of the server's owner, which the docstring of
    `jobos.server.app` lists. With them a pass reads what the server derived itself, such as a
    job's meetings, and writes a note where the owner's commands and the job's agent find it.
    `server` is the address at which the running server answers on this computer, such as
    `http://127.0.0.1:8760`, and `owner_token` the token that it takes for these requests.
    The two are for a request that `request` cannot make, and code that sends the token itself
    has to ask for the proof first, as `request` does.
    """

    def __init__(self, name: str, options: dict, store: Store, archive: Archive, ffmpeg: str,
                 server: str, owner_token: str):
        self.name = name
        self.options = copy.deepcopy(options)
        self.log = logging.getLogger(f"{log.name}.{name}")
        self.directory = files.private_dir(archive.root / "passes" / name)
        self.server = server
        self.owner_token = owner_token
        self._store = store
        self._archive = archive
        self._ffmpeg = ffmpeg

    @property
    def ffmpeg(self) -> str | None:
        """The path of the ffmpeg that the server cuts pictures with; None while there is
        none. It is looked for each time, so one that is installed later is found."""
        return programs.find(self._ffmpeg)

    def jobs(self) -> list[dict]:
        """The jobs, each with its short name (`slug`), its `name` and `created_at`."""
        return self._store.jobs()

    def clients(self) -> list[Client]:
        """The paired computers of every job, also those whose pairing has ended. A computer
        that was paired again is there once for each pairing."""
        return self._store.clients()

    def arrived(self, after: int, limit: int = 100, job: str | None = None) -> list[dict]:
        """The recordings whose `arrival` is larger than `after`, the oldest arrival first and
        `limit` of them at most: of every job, or of `job` alone.

        Each is a row of the records with one key more, `path`: where the archive has the
        file, and None where the server has deleted it since. A pass that keeps the arrival
        of the last row it has worked through, and asks for what is above it the next time,
        is given every recording once, and again when it is delivered again.
        """
        found = self._store.arrived(after, limit, job)
        for segment in found:
            segment["path"] = self._path(segment)
        return found

    def _path(self, segment: dict) -> Path | None:
        if segment["pruned_at"] is not None:
            return None
        try:
            return self._archive.path(segment["job"], segment["client"], segment["name"])
        except ArchiveError:
            # A row that names no file the archive could have. Raised here, the error would
            # come back at every question, and the pass would never see what follows the row.
            return None

    def frame(self, job: str, at: int, clients: Collection[str] | None = None,
              width: int | None = None) -> bytes:
        """The screen of the job's computer at the moment `at`, in seconds since 1970, as a
        JPEG. `clients` are the identifiers of the pairings to look in, for a moment at which
        more than one computer recorded, and `width` scales the picture.

        Where there is no picture to give, the error that is raised has a `code`, a stable
        word: `no_picture`, `not_kept`, `several_clients`, `no_ffmpeg` or `timeout`.
        """
        return timeline.frame(self._store, self._archive, job, at, clients, width, self._ffmpeg)

    def request(self, method: str, path: str, body: dict | None = None) -> tuple[int, Any]:
        """Make one of the owner's requests of the server. Returns the status of the answer,
        which can be a refusal, and what the answer holds, read as JSON. `path` has the
        request's query in it, and `body` is sent as JSON where there is one.

        The owner's token goes with the request. So what listens at `server` first has to show
        that it holds the token, each time and over the connection that the request then takes, as
        it has to for JobOS's own commands (`running.connected`). The server stops listening before
        it waits for the passes, and another program can have its port from then on. The proof is
        what a late request rests on, so whether the server is about to end is not looked at.

        Where there is no answer, the error that is raised has a `code`, a stable word:
        `no_proof` where what listens did not show that it holds the token, which it is then
        not sent, and `no_answer` where nothing answers. A server that takes longer than
        `REQUEST_SECONDS` counts as one that does not answer, and may have done what it was
        asked. An answer that is not JSON, as a picture, raises the `ValueError` of its
        reading.
        """
        # That module imports the one that starts the passes, so it is looked up here.
        from jobos.server import running

        headers = {"Authorization": f"Bearer {self.owner_token}"}
        if body is not None:
            headers["Content-Type"] = "application/json"
        sent, address = None if body is None else json.dumps(body), urlsplit(self.server)
        connection = running.connected(address.hostname, address.port, self.owner_token,
                                       REQUEST_SECONDS)
        if connection is None:
            # It is a no as well where nothing answers, which this question finds out without
            # the token.
            try:
                self._ask(http.client.HTTPConnection(address.netloc,
                                                     timeout=running.ANSWER_SECONDS),
                          "GET", "/v1/health")
            except http.client.HTTPException:
                pass        # something answers that speaks no HTTP
            raise RequestError("no_proof", f"what answers at {self.server} did not show that it "
                                           "holds the owner's token, which was not sent to it")
        status, answer = self._ask(connection, method, path, sent, headers)
        return status, json.loads(answer)

    def _ask(self, connection: http.client.HTTPConnection, method: str, path: str,
             body: str | None = None, headers: dict | None = None) -> tuple[int, bytes]:
        """One request to whatever listens at `server`, over `connection`, which ends with it: the
        status and the bytes of the answer. Nothing goes through a proxy. Raises `RequestError`
        where no answer comes in the time of the connection."""
        try:
            connection.request(method, path, body, headers or {})
            response = connection.getresponse()
            return response.status, response.read()
        except (OSError, http.client.NotConnected) as error:
            raise RequestError("no_answer", f"nothing answers at {self.server}: "
                                            f"{str(error) or 'it has ended'}") from error
        finally:
            connection.close()


def options(settings: dict) -> dict[str, dict]:
    """The `passes` part of the server's settings: the options of each pass that they name,
    by the name; empty where they name none."""
    return settings.get("passes") or {}


def _unused(name: str, packages: list[str]) -> str | None:
    """Why the name that `packages` register is not used, None where it is."""
    if bad_slug(name):
        # The rule for a job's short name, for the same reason: it names a directory too.
        return (f"The name {name} is not used: a pass keeps its files in a directory of its "
                "name, and such a name is lower-case letters, digits and hyphens, at most 63, "
                "does not start with a hyphen and is none that Windows keeps for a device.")
    if len(packages) > 1:
        return (f"The name {name} is registered more than once, by {engines._and(packages)}, so "
                "it is used from none of them. Uninstall all but one.")
    return None


def registered() -> tuple[list[engines.Entry], str | None]:
    """The names that installed packages register in the group, in their order, and None. Where
    what a package registers could not be read, its names are missing, and one sentence says so
    in the place of None.

    The group is read anew by each call. That loads no pass and runs nothing of any package.
    """
    found, unread = [], None
    try:
        try:
            read = entrypoints.points(GROUP)
        except entrypoints.Unread as some:
            read, unread = some.points, f"{some.says('pass')}."
        for name, points in sorted(read.items()):
            named = engines._once(sorted(((engines._package(point), point) for point in points),
                                         key=lambda pair: pair[0]))
            packages = [package for package, _ in named]
            unused = _unused(name, packages)
            found.append(engines.Entry(name, ", ".join(packages), unused=unused,
                                       point=None if unused else named[0][1]))
    except Exception as error:
        # Not one damaged package, but Python's search for the installed ones has failed.
        return [], ("The passes that installed packages register could not be read, so none is "
                    f"known: {engines._said(error)}")
    return found, unread


def _unregistered(name: str, entries: list[engines.Entry]) -> str:
    """What is said of a name in the settings that no package registers."""
    names = [entry.name for entry in entries if not entry.unused]
    there = (f": there {'is' if len(names) == 1 else 'are'} {engines._and(names)}" if names
             else " or any other")
    return (f"The setting `passes` names {name!r}, and no pass is registered under that name"
            f"{there}. A pass of a package that was installed since the server started is found "
            "when the server is started again.")


def listed(settings: dict) -> tuple[list[dict], str | None]:
    """The passes as `jobos server passes` lists them, and the sentence of `registered` where
    what a package registers could not be read.

    Each is an object with its `name`, its `source` (the name and the version of the
    package), whether the settings name it (`chosen`), whether it is `used`, and `says`: why a
    name is not used, and None for one that is. The names in the settings that nothing
    registers follow the registered ones, with no `source`. Beside a package that could not be
    read they are left out, since any of them may be one of its names. No pass is loaded.
    """
    entries, unread = registered()
    wanted = options(settings)
    found = [{"name": entry.name, "source": entry.source, "chosen": entry.name in wanted,
              "used": entry.unused is None, "says": entry.unused} for entry in entries]
    if unread is None:
        known = {entry.name for entry in entries}
        found += [{"name": name, "source": None, "chosen": True, "used": False,
                   "says": _unregistered(name, entries)} for name in wanted if name not in known]
    return found, unread


def _raised(error: BaseException) -> str:
    """What the log has of an error that ended the run of a pass: its kind, and the lines of code
    that it came through. Its text is left out. A pass works on what was recorded and can repeat it
    there, and no deletion reaches the log."""
    return (f" {type(error).__name__}, raised at:\n"
            + "".join(traceback.format_tb(error.__traceback__)).rstrip())


class Runner(threading.Thread):
    """The thread of one pass that the settings name.

    What the package's code does is done here and nowhere else: its import, the making of the
    pass and its run. So a package that takes long to import, or never comes back from it,
    holds up neither the listener nor another pass, nor the server's end. The thread does not
    keep the process alive either. `context` gives a new `Context` for the pass each time that
    it is made.

    A pass that cannot be loaded or made when the server starts is broken: one sentence says
    how, and the thread ends. One that could be made is made and run again whenever its run
    ends while the server goes on, after a pause (`PAUSE`), also where it then cannot be made:
    what keeps it from that, such as a full disk, can pass.
    """

    def __init__(self, entry: engines.Entry, context: Callable[[], Context],
                 stop: threading.Event, clock: Callable[[], float] = time.monotonic,
                 wait: Callable[[float], Any] | None = None):
        super().__init__(name=f"jobos-pass-{entry.name}", daemon=True)
        self.who = f"The pass {entry.name} of the package {entry.source}"
        self.entry = entry
        self.context = context
        self.stop = stop
        self.clock = clock
        self.wait = wait or stop.wait

    def run(self) -> None:
        made, says = self._made()
        if made is None:
            log.warning("%s", says)
            return
        pause = PAUSE
        while not self.stop.is_set():
            began, raised = self.clock(), ""
            if made is None:
                made, says = self._made()
            if made is not None:
                says = f"{self.who} returned while the server runs."
                try:
                    made.run(self.stop)
                except BaseException as error:
                    says, raised = f"{self.who} failed.", _raised(error)
            if self.stop.is_set():
                if raised:
                    log.error("%s%s", says, raised)
                return
            if self.clock() - began >= LASTED:
                pause = PAUSE
            log.error("%s It is tried again in %d seconds.%s", says, pause, raised)
            # What the run held, such as an open file, is let go before the pass is made anew.
            made = None
            self.wait(pause)
            pause = min(2 * pause, PAUSE_MOST)

    def _made(self) -> tuple[Any, str | None]:
        """A new pass, or None and the sentence that says why there is none. Whatever the
        package's code raises is caught, since it is not ours: also `SystemExit`, which would
        end this thread without a word."""
        try:
            make = self.entry.point.load()
        except BaseException as error:
            return None, f"{self.who} could not be loaded: {engines._said(error)}"
        try:
            made = make(self.context())
            runs = callable(getattr(made, "run", None))
        except BaseException as error:
            return None, f"{self.who} could not be made: {engines._said(error)}"
        if not runs:
            return None, f"{self.who} is no pass: what its entry point gave has no method `run`."
        return made, None


def start(settings: dict, store: Store, archive: Archive, ffmpeg: str, server: str,
          owner_token: str, stop: threading.Event) -> list[Runner]:
    """Start the passes that the settings name. Returns their threads, which end once `stop`
    is set and which the caller joins before it closes the records. The server answers at
    `server` by now, since a pass may ask it from the moment it is made.

    A name in the settings that nothing registers, or that is not used, is said in the log.
    Beside a package that could not be read, that package is said there and not the names that
    nothing registers, since any of them may be one of its names. Where the settings name no
    pass, the group is not read.
    """
    wanted = options(settings)
    if not wanted:
        return []
    entries, unread = registered()
    if unread:
        log.warning("%s", unread)
    known = {entry.name: entry for entry in entries}
    threads = []
    for name, given in wanted.items():
        entry = known.get(name)
        if entry is None:
            if not unread:
                log.warning("%s", _unregistered(name, entries))
        elif entry.unused:
            log.warning("The setting `passes` names %r. %s", name, entry.unused)
        else:
            context = functools.partial(Context, name, given, store, archive, ffmpeg, server,
                                        owner_token)
            threads.append(Runner(entry, context, stop))
    for thread in threads:
        thread.start()
    return threads


def join(threads: list[Runner], seconds: float) -> None:
    """Wait until the passes have ended, `seconds` at most for all of them together. One that
    has not by then is named in the log and left to itself."""
    until = time.monotonic() + seconds
    for thread in threads:
        thread.join(max(0.0, until - time.monotonic()))
    for thread in threads:
        if thread.is_alive():
            log.warning("%s has not ended, and the server ends without it.", thread.who)
