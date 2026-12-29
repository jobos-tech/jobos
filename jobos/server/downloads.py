"""Downloads: a stretch of a recorded day as video files that a person keeps.

A person asks for a stretch of one computer. Before that he is told what its files would hold: the
moment at which they begin and end, how much room they need, and what is left out because it has no
picture (`Downloads.plan`). What keeps a stretch from being built is refused then already, with the
same sentence as by the asking itself. The server builds one download at a time, the one that was
asked for first (`Downloads.run`), and keeps it until the person deletes it.

A download is a row of `downloads` in the records. Its `state` says where it stands:

- `waiting`: it was asked for, and its turn has not come;
- `running`: it is being built;
- `ready`: its files are there;
- `failed`: nothing was made of it, and `reason` says why;
- `canceled`: a person took it back before it was ready;
- `removing`: its files are to go. That is written down before the first of them is removed, and
  the row is the last to go. So a file that cannot be removed now is known, and is tried again.

`download_recordings` names the recordings that a download is made from. It is written anew when
its build begins, and the build reads no other.

The files of a job lie in `<data>/jobs/<job>/downloads`, on the disk of the archive, as
`<number>-<file>.mp4`. Each build has a directory of its own beside them, whose name ends in
`.part`. As long as a build can still write there the row has a `mark`, which names the process of
the server. Whoever removes a download waits until the mark is gone, so nothing comes back behind
him. A row is `ready` only once its files are in their place, and a file that no such row names is
removed when a server starts (`Downloads.begin`). So a server that is ended at any moment leaves no
copy that nobody knows of, and the next one builds the download again.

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
import secrets
import sqlite3
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO

from jobos import files, ring
from jobos.client import describe
from jobos.server import building, changes, clock, page, pieces, play, timeline
from jobos.server.archive import GIGABYTE, Archive
from jobos.server.building import BuildError, Made, Piece
from jobos.server.refused import Refused
from jobos.server.store import Store

LIMIT_GB = 10
"""How many gigabytes all downloads take together at the most where the setting `downloads_gb` does
not say it."""

SHORTEST_SECONDS = 20
"""The shortest stretch of which a file is made."""

EVERY = 1.0
"""Seconds from one look for a download that waits to the next."""

AGAIN = 60.0
"""Seconds until a file is tried again that could not be removed, and until the server looks again
after an error of its records."""

LET_GO_SECONDS = 10.0
"""How long whoever removes a download waits for its build to end. A program of a build is ended
within a second, and its directory goes then."""

_SHOWN = ("number", "clients", "first", "last", "state", "bytes", "count", "done", "files",
          "pieces", "asked_at", "ended_at", "reason")
"""The columns that whoever asks for the downloads is given."""

_LISTS = ("clients", "files", "pieces")
"""Those of them that hold a list as JSON."""

_ADDRESS = re.compile(r"/v1/owner/jobs/([^/]+)/downloads"
                      r"(?:/([1-9][0-9]{0,17})/(cancel|delete|pass))?")

_REQUEST = re.compile(r"[0-9a-f]{32}")

_OURS = re.compile(r"([1-9][0-9]*)-(?:[1-9][0-9]*\.mp4|[0-9a-f]{8}\.part)")
"""What JobOS makes in the directory of a job's downloads: a finished file and the directory of a
build, each with the number of its download in front."""

_OFF = "this server builds no downloads: downloads_gb in its server.json is 0"
_FAILED = "the server could not build it: its log says more"

_IS = {"waiting": "waits", "running": "is being built", "ready": "is finished",
       "failed": "has failed", "canceled": "was canceled"}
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

    def shown(self) -> dict:
        return {"from": self.first, "to": self.last, "clients": self.clients,
                "begins": self.begins, "ends": self.ends, "pieces": len(self.pieces),
                "size": _size(self.pieces), "reserves": _reserves(self.pieces), "gaps": self.gaps}


def _size(made_from: list[Piece]) -> int:
    """How many bytes the files of a download take at the most. Its recordings count whole, because
    each is made into a piece as a whole before the join cuts the first one and the last."""
    return sum(building.size(piece.picture) for piece in made_from)


def _reserves(made_from: list[Piece]) -> int:
    """How many bytes its build can take: the pieces, the files that are joined from them, a tenth
    more, and 10 MB for what is little."""
    return _size(made_from) * 22 // 10 + 10_000_000


@dataclass(frozen=True)
class _Work:
    """A download that is being built here."""

    number: int
    job: str
    clients: list[str]
    first: int
    last: int
    mark: str
    pieces: list[Piece]
    most: int
    """How many bytes the build may take."""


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

    def _row(self, job: str, number: int, removing: bool = False) -> sqlite3.Row:
        """A download of the job. One that is being removed is there for no one any more but for
        whoever says that it may be."""
        row = self.store._one("SELECT * FROM downloads WHERE job = ? AND number = ?",
                              (job, number))
        if row is None or row["state"] == "removing" and not removing:
            raise Refused(404, "no_download", f"{job} has no download {number}")
        return row

    def entry(self, job: str, number: int) -> dict:
        """One download of a job, as it is listed."""
        return _shown(self._row(job, number))

    # Asking

    def plan(self, job: str, first: int, last: int, clients: list[str] | None = None) -> dict:
        """What a download of the stretch from `first` up to `last` would hold. Nothing is written
        down. Raises `Refused` with whatever `ask` would refuse now.

        `clients` names the pairings of one computer. Without it the computer is meant that alone
        recorded then.
        """
        plan = self._plan(job, first, last, clients)
        self._has_room(_reserves(plan.pieces))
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
            needs = _reserves(plan.pieces)
            self._has_room(needs)
            now = self.store.clock()
            number = db.execute(
                "INSERT INTO downloads (job, request, clients, first, last, state, bytes, count, "
                "done, asked_at) VALUES (?, ?, ?, ?, ?, 'waiting', ?, ?, 0, ?)",
                (job, request, json.dumps(plan.clients), first, last, needs, len(plan.pieces),
                 now)).lastrowid
            _note(db, number, plan.pieces)
            changes.made(db, now, way, "download_asked", job, str(number))
        return self.entry(job, number), True

    def _asked_before(self, job: str, request: str | None) -> dict | None:
        # A command has no identifier, and in the records nothing equals none.
        row = self.store._one("SELECT * FROM downloads WHERE job = ? AND request = ?",
                              (job, request))
        return None if row is None else _shown(row)

    def _plan(self, job: str, first: int, last: int, clients: list[str] | None) -> _Plan:
        if not self.limit:
            raise Refused(409, "downloads_off", _OFF)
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
        return _Plan(clients, first, last, round(begins, 3), self._pieces(job, kept), gaps)

    def _pieces(self, job: str, pictures: list[dict]) -> list[Piece]:
        """Picture recordings with the sound that lies under each, as a build takes them."""
        return [Piece(row, play._sounds(self.store, job, row)) for row in pictures]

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

    # Saving

    def file(self, job: str, number: int, file: int) -> tuple[Path, str]:
        """Where a file of a finished download lies, and the name under which it is saved. `file`
        is 1 for the first. Raises `Refused` where there is none."""
        row = self._row(job, number)
        if row["state"] != "ready":
            raise _not_so(row, "only a finished one has a file")
        found = json.loads(row["files"])
        if not 1 <= file <= len(found):
            raise Refused(404, "no_download", f"download {number} has no file {file}")
        begins = clock.of(self.store, job).at(found[file - 1]["begins"])
        which = f"-{file}" if len(found) > 1 else ""
        return (self._where(job) / found[file - 1]["name"],
                f"{job}-{begins:%Y-%m-%d-%H%M%S}{which}.mp4")

    def opened(self, job: str, number: int, file: int) -> tuple[BinaryIO, str] | None:
        """A file of a finished download, open for reading, and the name under which it is saved.
        None where there is none now, for whatever reason."""
        try:
            path, name = self.file(job, number, file)
            return files.patiently(open, path, "rb"), name
        except (Refused, OSError):
            return None

    # Building

    def begin(self) -> None:
        """What a server does before it answers anybody: what an earlier one was building waits
        again, and no file of it stays."""
        self._none_in_hand()
        self._sweep()

    def _none_in_hand(self) -> None:
        """Note that nothing is being built, and have wait again what was."""
        with self.store.transaction() as db:
            db.execute("UPDATE downloads SET state = 'waiting', done = 0 WHERE state = 'running'")
            db.execute("UPDATE downloads SET mark = NULL WHERE mark IS NOT NULL")

    def _sweep(self) -> None:
        """Remove what no finished download names, and the rows of those that are `removing` with
        it. A file that cannot be removed is logged, and stays for the next time. While something
        is being built this is not called: its files are in no row."""
        named = {(row["job"], file["name"]) for row in self.store._all(
                     "SELECT job, files FROM downloads WHERE state = 'ready'")
                 for file in json.loads(row["files"])}
        for job in self.store.jobs():
            for path, number in self._ours(job["slug"]):
                if (job["slug"], path.name) not in named:
                    _drop(path, number)
        for row in self.store._all("SELECT job, number FROM downloads WHERE state = 'removing' "
                                   "ORDER BY number"):
            self.removed(row["job"], row["number"])

    def run(self, stop: threading.Event, every: float = EVERY, again: float = AGAIN) -> None:
        """Build what waits, one after the other, until `stop` is set. An error of the records can
        leave a row that says something else than what is so, and everything is begun anew then."""
        while not stop.is_set():
            try:
                self._none_in_hand()
                swept = time.monotonic()
                while not stop.is_set():
                    if time.monotonic() - swept >= again:
                        self._sweep()
                        swept = time.monotonic()
                    if not self.build(stop):
                        stop.wait(every)
            except Exception:
                log.exception("the downloads could not be looked at; the server tries it again")
                stop.wait(again)

    def build(self, stop: threading.Event) -> bool:
        """Build the download that was asked for first. Returns whether one waited.

        One that cannot be built is `failed` afterward, with one sentence as its reason. One that
        was taken back meanwhile stays as it is, and one whose server ends (`stop`) waits again. Of
        all of these no file is left, and of one that is ready its files alone.
        """
        work = self._claimed()
        if work is None:
            return False
        ready = False
        try:
            made = self._made(work, stop)
            placed = self._placed(work, made)
            told, placed[-1]["gap"] = self._told(work, made)
            ready = self._ready(work, placed, told)
        except BuildError as error:
            if error.code != "gone":
                self._failed(work, str(error))
        except OSError as error:
            # Its text has a path, which the log is not to hold.
            log.error("a file of the download %d of %s could not be written: %s", work.number,
                      work.job, error.strerror)
            self._failed(work, _FAILED)
        except Exception:
            log.exception("the download %d of %s could not be built", work.number, work.job)
            self._failed(work, _FAILED)
        finally:
            self._let_go(work, ready)
        return True

    def _claimed(self) -> _Work | None:
        """Take the download in hand that was asked for first, and None where none waits. Its
        recordings are looked up as they are now: some can have been deleted since it was asked
        for, and others can have come."""
        if self.store._one("SELECT 1 FROM downloads WHERE state = 'waiting'") is None:
            return None             # a look every second does not hold up who writes
        with self.store.transaction() as db:
            row = db.execute("SELECT * FROM downloads WHERE state = 'waiting' ORDER BY number "
                             "LIMIT 1").fetchone()
            if row is None:
                return None
            job, first, last = row["job"], row["first"], row["last"]
            clients = json.loads(row["clients"])
            made_from = self._pieces(job, pieces.found(self.store, job, clients, first,
                                                       last)["pieces"])
            work = _Work(row["number"], job, clients, first, last,
                         f"{os.getpid()}-{secrets.token_hex(4)}", made_from, _reserves(made_from))
            db.execute("UPDATE downloads SET state = 'running', mark = ?, bytes = ?, count = ?, "
                       "done = 0 WHERE number = ?",
                       (work.mark, work.most, len(made_from), work.number))
            db.execute("DELETE FROM download_recordings WHERE download = ?", (work.number,))
            _note(db, work.number, made_from)
        return work

    def _made(self, work: _Work, stop: threading.Event) -> list[Made]:
        """Make the files of a download in a directory of this build alone. A program of a server
        that was killed can still write into another one. Raises `BuildError`, with `gone` where
        the server ends or the download is no longer to be built."""
        if not self.limit:
            raise BuildError("downloads_off", _OFF)
        if self.taken() > self.limit:
            raise BuildError("downloads_full", f"the downloads may take {self.limit // GIGABYTE} "
                                               "GB together, and there is no room left")

        def gone() -> bool:
            return stop.is_set() or self.store._one(
                "SELECT 1 FROM downloads WHERE number = ? AND state = 'running' AND mark = ?",
                (work.number, work.mark)) is None

        def spare(length: int) -> None:
            if not self.archive.spares(length):
                raise BuildError("no_room", "the server's disk has no room left beside what it "
                                            "keeps for recordings")

        def done(count: int) -> None:
            with self.store.transaction() as db:
                db.execute("UPDATE downloads SET done = ? WHERE number = ? AND mark = ?",
                           (count, work.number, work.mark))

        where = files.private_dir(
            self._where(work.job) / f"{work.number}-{work.mark.partition('-')[2]}.part")
        return building.build(self.archive, work.job, work.pieces, work.first, work.last, where,
                              work.most, self.ffmpeg, gone, spare, done)

    def _placed(self, work: _Work, made: list[Made]) -> list[dict]:
        """Move the finished files into their place, and give what the row says of them. Their
        bytes are on the disk before it says so."""
        placed = []
        for file, one in enumerate(made, 1):
            target = self._where(work.job) / f"{work.number}-{file}.mp4"
            # Windows writes no file to the disk that is opened for reading alone.
            with files.patiently(open, one.path, "r+b") as finished:
                os.fsync(finished.fileno())
                size = os.fstat(finished.fileno()).st_size
            files.patiently(os.replace, one.path, target)
            placed.append({"name": target.name, "bytes": size, "begins": round(one.begins, 3),
                           "ends": round(one.ends, 3), "gap": []})
        return placed

    def _told(self, work: _Work, made: list[Made]) -> tuple[list[dict], list[dict]]:
        """What is in the files, piece by piece: the number of its file, the second of the file at
        which it begins, the moment that it shows there, and what of the stretch is missing before
        it. Then what is missing behind the last one, which is the `gap` of the last file. What was
        recorded after one that reaches the end of the stretch is in no file, and is not
        missing."""
        told, reached = [], work.first
        for file, one in enumerate(made, 1):
            ends = [moment + after - second for (second, moment), (after, _)
                    in zip(one.pieces, one.pieces[1:])] + [one.ends]
            for (second, moment), end in zip(one.pieces, ends):
                told.append({"file": file, "second": round(second, 3), "moment": round(moment, 3),
                             "gap": pieces.missing(self.store, work.job, work.clients, reached,
                                                   round(moment), ())})
                reached = max(reached, round(end))
        return told, pieces.missing(self.store, work.job, work.clients, reached, work.last, ())

    def _ready(self, work: _Work, placed: list[dict], told: list[dict]) -> bool:
        """Note that a download is ready, unless it was taken back since. Returns whether it is."""
        with self.store.transaction() as db:
            now = self.store.clock()
            ready = db.execute(
                "UPDATE downloads SET state = 'ready', bytes = ?, files = ?, pieces = ?, "
                "ended_at = ? WHERE number = ? AND state = 'running' AND mark = ?",
                (sum(file["bytes"] for file in placed), json.dumps(placed), json.dumps(told), now,
                 work.number, work.mark)).rowcount == 1
            if ready:
                changes.made(db, now, "server", "download_ready", work.job, str(work.number))
        if ready:
            log.info("the download %d of %s is ready: %d bytes", work.number, work.job,
                     sum(file["bytes"] for file in placed))
        return ready

    def _failed(self, work: _Work, reason: str) -> None:
        with self.store.transaction() as db:
            db.execute("UPDATE downloads SET state = 'failed', bytes = 0, reason = ?, "
                       "ended_at = ? WHERE number = ? AND state = 'running' AND mark = ?",
                       (reason, self.store.clock(), work.number, work.mark))
        log.info("the download %d of %s was not built: %s", work.number, work.job, reason)

    def _let_go(self, work: _Work, ready: bool) -> None:
        """Remove what a build leaves, and note that nothing is written for the download any more.
        One that is still said to be built waits again: its server ends."""
        for path in self._files(work.job, work.number):
            if not ready or path.suffix == ".part":
                _drop(path, work.number)
        with self.store.transaction() as db:
            for change in ("state = 'waiting', done = 0 WHERE state = 'running' AND",
                           "mark = NULL WHERE"):
                db.execute(f"UPDATE downloads SET {change} number = ? AND mark = ?",
                           (work.number, work.mark))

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
            elif row["state"] != "canceled":
                raise _not_so(row, "delete it")
        return self.entry(job, number)

    def delete(self, job: str, number: int, way: str) -> bool:
        """Delete a download with its files. Raises `Refused` for one that waits or is being built.

        Returns whether something of it is left for now, as a file that another program has open on
        Windows. Its bytes count until that is gone too.
        """
        with self.store.transaction() as db:
            row = self._row(job, number, removing=True)
            if row["state"] in ("waiting", "running"):
                raise _not_so(row, "cancel it first")
            if row["state"] != "removing":
                db.execute("UPDATE downloads SET state = 'removing' WHERE number = ?", (number,))
                changes.made(db, self.store.clock(), way, "download_deleted", job, str(number))
        return not self.removed(job, number)

    def removed(self, job: str, number: int) -> bool:
        """Remove the files of a download that is `removing`, and with the last of them its row.
        Returns whether all of it is gone. It is safe to do again."""
        if self._is_in_hand(number):
            return False
        gone = all([_drop(path, number) for path in self._files(job, number)])
        if gone:
            with self.store.transaction() as db:
                db.execute("DELETE FROM download_recordings WHERE download = ?", (number,))
                db.execute("DELETE FROM downloads WHERE number = ?", (number,))
        return gone

    def _is_in_hand(self, number: int) -> bool:
        """Whether a build can still write a file of a download, after a wait for its end. A server
        that was killed writes none, whatever its mark says."""
        # That module imports the one that starts a server, which imports this one.
        from jobos.server import running

        until = time.monotonic() + LET_GO_SECONDS
        while True:
            row = self.store._one("SELECT mark FROM downloads WHERE number = ?", (number,))
            if row is None or row["mark"] is None or not running.alive(
                    int(row["mark"].partition("-")[0])):
                return False
            if time.monotonic() >= until:
                return True
            time.sleep(0.1)

    # The files

    def _where(self, job: str) -> Path:
        """The directory that has the files of a job's downloads."""
        return self.archive.root / "jobs" / job / "downloads"

    def _ours(self, job: str) -> list[tuple[Path, int]]:
        """What JobOS has made there, each with the number of its download."""
        try:
            names = os.listdir(self._where(job))
        except FileNotFoundError:
            return []
        return [(self._where(job) / name, int(found[1])) for name in names
                if (found := _OURS.fullmatch(name))]

    def _files(self, job: str, number: int) -> list[Path]:
        """What is there of one download: its finished files, and the directories of its builds."""
        return [path for path, of in self._ours(job) if of == number]


def start(downloads: Downloads, stop: threading.Event) -> threading.Thread:
    """Run `Downloads.run` in a thread of its own. Returns the thread, which ends soon after `stop`
    is set and which the caller joins before it closes the records."""
    thread = threading.Thread(target=downloads.run, args=(stop,), name="jobos-downloads",
                              daemon=True)
    thread.start()
    return thread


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
        POST .../downloads/<number>/pass    201 with `{"pass", "expires_in"}`: a browser fetches
                                            the file `file` with it once (`page.route`)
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
        _takes(body, ("file",) if match[3] == "pass" else ())
        number = int(match[2])
        if match[3] == "pass":
            file = body.get("file")
            if not isinstance(file, int) or isinstance(file, bool):
                raise Refused(400, "bad_request", "file is the number of one of its files, 1 for "
                                                  "the first")
            kept.file(job, number, file)
            return 201, {"pass": handler.service.page.pass_for((job, number, file)),
                         "expires_in": page.PASS_SECONDS}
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


def _note(db: sqlite3.Connection, number: int, made_from: list[Piece]) -> None:
    """Write down the recordings of a download, each by its pairing and its name."""
    db.executemany("INSERT INTO download_recordings (download, client, name) VALUES (?, ?, ?)",
                   {(number, row["client"], row["name"])
                    for piece in made_from for row in (piece.picture, *piece.sounds)})


def _drop(path: Path, number: int) -> bool:
    """Remove a file of a download, or the directory of a build. Returns whether it is gone. The
    log names no path."""
    try:
        if path.suffix == ".part":
            for name in os.listdir(path):
                files.remove(path / name)
            files.patiently(os.rmdir, path)
        else:
            files.remove(path)
    except FileNotFoundError:
        pass            # somebody else has removed it
    except OSError as error:
        log.warning("a file of the download %d stays for now: it could not be removed (%s)",
                    number, error.strerror)
        return False
    return True


def _shown(row: sqlite3.Row) -> dict:
    """A download as whoever asks for it is given it."""
    return {key: json.loads(row[key]) if key in _LISTS and row[key] is not None else row[key]
            for key in _SHOWN}


def _not_so(row: sqlite3.Row, advice: str) -> Refused:
    return Refused(409, "not_so", f"download {row['number']} {_IS[row['state']]}: {advice}")
