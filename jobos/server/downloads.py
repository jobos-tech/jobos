"""Downloads: a stretch of a recorded day as video files that a person keeps.

A person asks for a stretch of one computer. Before that he is told what its files would hold: the
moment at which they begin and end, how much room they need, and what is left out because it has no
picture (`Downloads.plan`). What keeps a stretch from being built is refused then already, with the
same sentence as by the asking itself.

A download is a row of `downloads` in the records. Its `state` says where it stands:

- `waiting`: it was asked for, and its turn has not come;
- `running`: it is being built;
- `ready`: its files are there;
- `failed`: nothing was made of it, and `reason` says why;
- `canceled`: a person took it back before it was ready;
- `removing`: its files are to go. That is written down before the first of them is removed, and
  the row is the last to go. So a file that cannot be removed now is known, and is tried again.

`download_recordings` names the recordings that a download is made from.

All downloads together take no more room than the setting `downloads_gb` allows. A row counts with
all that its build can take from the moment on at which it is asked for, once it is ready with the
bytes of its files, and with nothing when it has failed or was canceled. The sum is taken in the
transaction that adds to it, so two who ask at the same moment cannot take the same room. The room
that the server keeps free for its recordings stays free beside that (`Archive.spares`).
"""

from __future__ import annotations

import json
import logging
import os
import re
import sqlite3
from dataclasses import dataclass
from pathlib import Path

from jobos import files, ring
from jobos.client import describe
from jobos.server import building, changes, clock, pieces, play, timeline
from jobos.server.archive import GIGABYTE, Archive
from jobos.server.building import BuildError, Piece
from jobos.server.refused import Refused
from jobos.server.store import Store

LIMIT_GB = 10
"""How many gigabytes all downloads take together at the most where the setting `downloads_gb` does
not say it."""

SHORTEST_SECONDS = 20
"""The shortest stretch of which a file is made."""

_SHOWN = ("number", "clients", "first", "last", "state", "bytes", "count", "done", "files",
          "pieces", "asked_at", "ended_at", "reason")
"""The columns that whoever asks for the downloads is given."""

_LISTS = ("clients", "files", "pieces")
"""Those of them that hold a list as JSON."""

_ADDRESS = re.compile(r"/v1/owner/jobs/([^/]+)/downloads(?:/([1-9][0-9]{0,17})/(cancel|delete))?")

_REQUEST = re.compile(r"[0-9a-f]{32}")

_IS = {"waiting": "waits", "running": "is being built", "ready": "is finished",
       "failed": "has failed"}
"""How the sentences say of a download that it is in a state."""

log = logging.getLogger("jobos.server")


@dataclass(frozen=True)
class _Plan:
    """What a download of a stretch is made of, by the records as they are."""

    clients: list[str]
    first: int
    last: int

    begins: float
    """The moment that the first file shows first."""

    pieces: list[Piece]

    gaps: list[dict]
    """What of the stretch is not in it (`pieces.missing`)."""

    @property
    def ends(self) -> int:
        """The moment at which it ends, as far as the computer said when its recordings ended."""
        return min(self.last, max(pieces.span(piece.picture)[1] for piece in self.pieces))

    @property
    def size(self) -> int:
        """How many bytes its files take at the most. Its recordings count whole, because each is
        made into a piece as a whole before the join cuts the first one and the last."""
        return sum(building.size(piece.picture) for piece in self.pieces)

    @property
    def reserves(self) -> int:
        """How many bytes its build can take: the pieces, the files that are joined from them, a
        tenth more, and 10 MB for what is little."""
        return self.size * 22 // 10 + 10_000_000

    @property
    def recordings(self) -> set[tuple[str, str]]:
        """What it is made from: the pairing and the name of each picture and sound recording."""
        return {(row["client"], row["name"])
                for piece in self.pieces for row in (piece.picture, *piece.sounds)}

    def shown(self) -> dict:
        return {"from": self.first, "to": self.last, "clients": self.clients,
                "begins": self.begins, "ends": self.ends, "pieces": len(self.pieces),
                "size": self.size, "reserves": self.reserves, "gaps": self.gaps}


class Downloads:
    """The downloads of all jobs of a server, which may take `limit_gb` gigabytes together. With 0
    none is built. A command that opens the records has one of its own beside that of the running
    server."""

    def __init__(self, store: Store, archive: Archive, ffmpeg: str = "ffmpeg",
                 limit_gb: int = LIMIT_GB):
        self.store = store
        self.archive = archive
        self.ffmpeg = ffmpeg
        self.limit = limit_gb * GIGABYTE

    # What there is

    def listed(self, job: str) -> list[dict]:
        """The downloads of a job, the newest first, without those that are being removed."""
        return [_shown(row) for row in self.store._all(
            "SELECT * FROM downloads WHERE job = ? AND state != 'removing' ORDER BY number DESC",
            (job,))]

    def taken(self) -> int:
        """How many bytes the downloads of all jobs take, with what is held for those that wait or
        are being built."""
        return self.store._one("SELECT COALESCE(SUM(bytes), 0) FROM downloads")[0]

    def _row(self, job: str, number: int) -> sqlite3.Row:
        row = self.store._one("SELECT * FROM downloads WHERE job = ? AND number = ?",
                              (job, number))
        if row is None:
            raise Refused(404, "no_download", f"{job} has no download {number}")
        return row

    # Asking

    def plan(self, job: str, first: int, last: int, clients: list[str] | None = None) -> dict:
        """What a download of the stretch from `first` up to `last` would hold. Nothing is written
        down. Raises `Refused` with whatever `ask` would refuse now.

        `clients` names the pairings of one computer. Without it the computer is meant that alone
        recorded then.
        """
        plan = self._plan(job, first, last, clients)
        self._has_room(plan.reserves)
        return plan.shown()

    def ask(self, job: str, first: int, last: int, clients: list[str] | None, way: str,
            request: str | None = None) -> tuple[dict, bool]:
        """Ask for a download, which waits for its turn then. Returns it, and whether it is new.

        `request` is an identifier of the asker's own. One that was used for the job before gives
        the download that was asked for with it, whatever stretch is named now: the first answer
        can have been lost on its way. `way` is as in the record of changes.
        """
        made = self._asked_before(job, request)
        if made is not None:
            return made, False
        # The look into a recording takes a moment, so it is over before the records are held.
        plan = self._plan(job, first, last, clients)
        with self.store.transaction() as db:
            made = self._asked_before(job, request)
            if made is not None:
                return made, False          # its first request came at the same moment
            self._has_room(plan.reserves)
            now = self.store.clock()
            number = db.execute(
                "INSERT INTO downloads (job, request, clients, first, last, state, bytes, count, "
                "done, asked_at) VALUES (?, ?, ?, ?, ?, 'waiting', ?, ?, 0, ?)",
                (job, request, json.dumps(plan.clients), first, last, plan.reserves,
                 len(plan.pieces), now)).lastrowid
            db.executemany("INSERT INTO download_recordings (download, client, name) "
                           "VALUES (?, ?, ?)", [(number, *one) for one in plan.recordings])
            changes.made(db, now, way, "download_asked", job, str(number))
        return _shown(self._row(job, number)), True

    def _asked_before(self, job: str, request: str | None) -> dict | None:
        # A command has no identifier, and in the records nothing equals none.
        row = self.store._one("SELECT * FROM downloads WHERE job = ? AND request = ?",
                              (job, request))
        return None if row is None else _shown(row)

    def _plan(self, job: str, first: int, last: int, clients: list[str] | None) -> _Plan:
        if not self.limit:
            raise Refused(409, "downloads_off",
                          "this server builds no downloads: downloads_gb in its server.json is 0")
        if last - first < SHORTEST_SECONDS:
            raise Refused(400, "bad_stretch", f"a file is {SHORTEST_SECONDS} seconds long at the "
                                              f"least, and this stretch has {last - first}")
        if last - first > building.LONGEST_SECONDS:
            raise Refused(400, "bad_stretch",
                          f"a file holds {building.LONGEST_SECONDS // 3600} hours at the most, and "
                          "this stretch is longer: choose a shorter one")
        clients = self._computer(job, first, last, clients)
        kept, begins = pieces.found(self.store, job, clients, first, last)["pieces"], None
        while kept and begins is None:
            try:
                begins = building.cut(self.archive, job, kept[0], first, self.ffmpeg)
            except BuildError as error:
                if error.code != "nothing":
                    raise self._uncut(job, first, error) from error
                kept = kept[1:]     # it had ended before the stretch, or cannot be read
        gaps = pieces.missing(self.store, job, clients, first, last, map(pieces.span, kept))
        if not kept:
            gone = any(gap["why"] in ("not_kept", "deleted") for gap in gaps)
            raise Refused(404, "nothing_recorded", "the picture of that stretch is no longer kept, "
                                                   "and a file needs one" if gone else
                          f"no picture was recorded for {job} in that stretch")
        return _Plan(clients, first, last, round(begins, 3),
                     [Piece(row, play._sounds(self.store, job, row)) for row in kept], gaps)

    def _computer(self, job: str, first: int, last: int, named: list[str] | None) -> list[str]:
        """The pairings of the one computer that is meant: of those that are `named`, or without
        them of every one. Where nothing was recorded then, they are all of these.

        Raises `several_clients` where more than one computer recorded, and where two pairings of
        one name did at the same time (`pieces.apart`). `clients` has one identifier for each of
        them, which finds its recordings when it is given back here.
        """
        paired = self.store.clients()
        stands = timeline.computers(paired)
        asked = [client.id for client in paired if named is None or client.id in named]
        # No recording reaches further past its start than a period and the late seconds.
        recorded = [one for one in timeline.stretches(
                        self.store, job, first - ring.PERIOD - ring.LATE_SECONDS, last)
                    if one["client"] in asked and one["end"] > first]
        doubled = pieces.apart(recorded, stands)
        found: dict[str, list[str]] = {}
        for one in recorded:
            client, computer = one["client"], stands[one["client"]]
            found.setdefault(client if computer in doubled else computer, []).append(client)
        if len(found) > 1:
            raise Refused(409, "several_clients", "more than one computer recorded then; name one",
                          clients=sorted(one if one in those else those[0]
                                         for one, those in found.items()))
        meant = {stands[one] for one in found or asked}
        return [client for client in asked if stands[client] in meant]

    def _uncut(self, job: str, first: int, error: BuildError) -> Refused:
        """The refusal for a stretch whose first picture cannot be looked for (`building.cut`)."""
        if error.code == "no_ffmpeg":
            return Refused(503, "no_ffmpeg", f"{error}; a download is made with it")
        if error.code != "no_cut":
            return Refused(504, error.code, str(error))
        by = clock.of(self.store, job)
        asked, before, after = (None if at is None else by.written(at, "%H:%M:%S")
                                for at in (first, error.more["before"], error.more["after"]))
        places, there = ((f"at {before}", "there") if after is None else
                         (f"at {before} and at {after}", "one of the two"))
        return Refused(409, "no_cut", f"the picture can be cut {places}, and not nearer to "
                                      f"{asked}: ask from {there}", **error.more)

    def _has_room(self, needs: int) -> None:
        """Refuse a download whose build can take `needs` bytes where they are not to be had."""
        most = f"{self.limit // GIGABYTE} GB"
        if needs > self.limit:
            raise Refused(409, "downloads_full", f"this file needs up to {describe.size(needs)} "
                                                 f"while it is built, and the downloads may take "
                                                 f"{most} together: choose a shorter stretch")
        taken = self.taken()
        if taken + needs > self.limit:
            raise Refused(409, "downloads_full", f"the downloads take {describe.size(taken)} of "
                                                 f"the {most} that they may take, and this one "
                                                 f"needs up to {describe.size(needs)} while it is "
                                                 "built: delete one first")
        if not self.archive.spares(needs):
            kept = self.archive.reserve // GIGABYTE
            raise Refused(507, "no_room", f"this file needs up to {describe.size(needs)} on the "
                                          "server's disk while it is built, and "
                                          + (f"{kept} GB stay free there for recordings" if kept
                                             else "that much is not free there"))

    # Taking back

    def cancel(self, job: str, number: int, way: str) -> dict:
        """Take back a download that waits or is being built, and return it. One that is canceled
        already stays so. Raises `Refused` for one that has ended otherwise."""
        with self.store.transaction() as db:
            row = self._row(job, number)
            if row["state"] in ("waiting", "running"):
                now = self.store.clock()
                db.execute("UPDATE downloads SET state = 'canceled', bytes = 0, ended_at = ? "
                           "WHERE number = ?", (now, number))
                changes.made(db, now, way, "download_canceled", job, str(number))
            elif row["state"] == "removing":
                raise Refused(404, "no_download", f"{job} has no download {number}")
            elif row["state"] != "canceled":
                raise _not_so(row, "delete it")
        return _shown(self._row(job, number))

    def delete(self, job: str, number: int, way: str) -> bool:
        """Delete a download with its files. Raises `Refused` for one that waits or is being built.

        Returns whether something of it is left for now, as a file that another program has open on
        Windows. Its bytes count until that is gone too.
        """
        with self.store.transaction() as db:
            row = self._row(job, number)
            if row["state"] in ("waiting", "running"):
                raise _not_so(row, "cancel it first")
            if row["state"] != "removing":
                db.execute("UPDATE downloads SET state = 'removing' WHERE number = ?", (number,))
                changes.made(db, self.store.clock(), way, "download_deleted", job, str(number))
        return not self.removed(job, number)

    def removed(self, job: str, number: int) -> bool:
        """Remove the files of a download that is `removing`, and with the last of them its row.
        Returns whether all of it is gone. It is safe to do again."""
        gone = True
        for path in self._files(job, number):
            try:
                files.remove(path)
            except OSError as error:
                log.warning("a file of the download %d stays for now: it could not be removed "
                            "(%s)", number, error.strerror)
                gone = False
        if gone:
            with self.store.transaction() as db:
                db.execute("DELETE FROM download_recordings WHERE download = ?", (number,))
                db.execute("DELETE FROM downloads WHERE number = ?", (number,))
        return gone

    # Its files

    def _where(self, job: str) -> Path:
        """The directory that has the files of a job's downloads."""
        return self.archive.root / "jobs" / job / "downloads"

    def _files(self, job: str, number: int) -> list[Path]:
        """The files of a download that are there now."""
        try:
            names = os.listdir(self._where(job))
        except FileNotFoundError:
            return []
        return [self._where(job) / name for name in names
                if re.fullmatch(rf"{number}-[0-9]+\.mp4", name)]


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer the four requests for the downloads of a job, and None for any other. The listener
    has let the request through its gate for the owner's addresses before, and a page key through to
    what `jobos.server.page` lets it read and change.

        GET  .../downloads                  `{"downloads", "taken", "most"}`: `Downloads.listed`,
                                            and how many bytes those of all jobs take and may take
        POST .../downloads                  ask for one (`Downloads.ask`): 201 with
                                            `{"download"}`, or 200 with the one that was asked for
                                            with this `request` before. With `dry` nothing is asked
                                            for, and the answer is `{"plan"}`
        POST .../downloads/<number>/cancel  `{"download"}`
        POST .../downloads/<number>/delete  `{"deleted", "left"}`: its number, and whether a file
                                            of it is still to be removed
    """
    match = _ADDRESS.fullmatch(path)
    if not match or method != "POST" and (method != "GET" or match[2]):
        return None
    kept = handler.service.downloads
    job = handler.service.store.job(match[1])["slug"]
    if method == "GET":
        return 200, {"downloads": kept.listed(job), "taken": kept.taken(), "most": kept.limit}
    body = handler._json()
    if match[2]:
        _takes(body, ())
        number = int(match[2])
        if match[3] == "cancel":
            return 200, {"download": kept.cancel(job, number, handler.way)}
        return 200, {"deleted": number, "left": kept.delete(job, number, handler.way)}
    first, last, clients, request = _asked(body)
    if request is None:
        return 200, {"plan": kept.plan(job, first, last, clients)}
    made, new = kept.ask(job, first, last, clients, handler.way, request)
    return 201 if new else 200, {"download": made}


def _asked(body: dict) -> tuple[int, int, list[str] | None, str | None]:
    """What a request asks for: the first and the last moment, the pairings, and its identifier,
    which is None where it asks for the plan alone."""
    _takes(body, ("from", "to", "clients", "request", "dry"))
    first, last = body.get("from"), body.get("to")
    if not _is_moment(first) or not _is_moment(last) or first >= last:
        raise Refused(400, "bad_stretch", "a stretch is from and to, each in whole seconds since "
                                          "1970, and from is before to")
    clients = body.get("clients")
    if "clients" in body and not (isinstance(clients, list) and clients
                                  and all(isinstance(one, str) for one in clients)):
        raise Refused(400, "bad_request", "clients is a list of identifiers of the job's clients, "
                                          "and is left out where one computer alone recorded then")
    dry, request = body.get("dry", False), body.get("request")
    if not isinstance(dry, bool):
        raise Refused(400, "bad_request", "dry is true or false")
    if not dry and not (isinstance(request, str) and _REQUEST.fullmatch(request)):
        raise Refused(400, "bad_request", "request is 32 hexadecimal digits in lower case, new "
                                          "ones for each download")
    return first, last, clients, None if dry else request


def _is_moment(value: object) -> bool:
    return (isinstance(value, int) and not isinstance(value, bool)
            and 0 <= value < 10 ** timeline.END_DIGITS)


def _takes(body: dict, keys: tuple[str, ...]) -> None:
    """Refuse a request with a key that is none of `keys`, so that one that is spelled wrong is
    noticed."""
    others = sorted(set(body) - set(keys))
    if others:
        raise Refused(400, "bad_request", f"this request takes {', '.join(keys) or 'nothing'} and "
                                          f"not: {', '.join(others)}")


def _shown(row: sqlite3.Row) -> dict:
    """A download as whoever asks for it is given it."""
    return {key: json.loads(row[key]) if key in _LISTS and row[key] is not None else row[key]
            for key in _SHOWN}


def _not_so(row: sqlite3.Row, advice: str) -> Refused:
    return Refused(409, "not_so", f"download {row['number']} {_IS[row['state']]}: {advice}")
