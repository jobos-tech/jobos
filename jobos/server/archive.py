"""The archive: the server's copy of every recording, kept per job.

    <data>/jobs/<job>/recordings/<client>/<YYYYMMDD>/<segment>
    <data>/incoming/<client>/<segment>.<digest>.part

A segment arrives in pieces. The pieces are appended to a file under `incoming` and the file is
moved into place only when it is complete and its SHA-256 is the one the client announced, so
the archive never holds a file that is half there or damaged on the way. An upload that stopped
is continued from the size of its part file; nothing else has to be remembered about it. A file
that changed at its client in the meantime is another upload, with another digest. When one of
them is in its place, the others of its name are removed (`Archive.drop`).

The disk has other files than these on it, so the archive can be told to keep room free there
(`min_free_gb` in the settings). A piece that would leave less is refused before any of it is
written. What had arrived of its recording stays, and nothing is removed to make room.
"""

from __future__ import annotations

import contextlib
import hashlib
import math
import os
import re
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import BinaryIO

from jobos import files, ring

MAX_SEGMENT_BYTES = 4 * 1024 ** 3
"""Larger than any segment a recorder writes; a bound on what one upload may claim."""

GIGABYTE = 1000 ** 3
"""A gigabyte as the settings count it, and as JobOS says a size."""

MIN_FREE_GB = 5
"""How many gigabytes the server keeps free on the disk of its recordings where the setting
`min_free_gb` does not say it."""

PIECE = 4 * 1024 ** 2
"""How many bytes of a recording the recorder that JobOS ships sends at a time."""

_BLOCK = 256 * 1024
_SHA256 = re.compile(r"^[0-9a-f]{64}$")
_CLIENT = re.compile(r"^c_[0-9a-f]{6,32}$")
_JOB = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")


class ArchiveError(Exception):
    """An upload that cannot be taken as it was sent. `code` is a stable word for the caller."""

    def __init__(self, code: str, message: str, received: int | None = None):
        super().__init__(message)
        self.code = code
        self.received = received


class Archive:
    def __init__(self, root: Path | str, min_free_gb: int = 0):
        self.root = Path(root)
        # The bytes that the server keeps free on the disk of its recordings, 0 for none.
        self.reserve = min_free_gb * GIGABYTE
        # The names that somebody has in hand now: the lock of each, and how many threads hold
        # it or wait for it. `_table` is held for a look at this alone.
        self._locks: dict[tuple[str, str], list] = {}
        self._table = threading.Lock()
        # The bytes of the pieces that are being written now. `_looking` is held for a look at
        # this and at the free room.
        self._arriving = 0
        self._looking = threading.Lock()
        # The names whose file is in its place and that the disk has not taken yet (`place`).
        self._unwritten: set[tuple[str, str]] = set()

    def path(self, job: str, client: str, name: str) -> Path:
        """Where the complete segment `name` of `client` is kept for `job`."""
        _check(job, client, name)
        _, start = ring.parse_name(name)
        return self.root / "jobs" / job / "recordings" / client / _day(start) / name

    def _part(self, client: str, name: str, sha256: str) -> Path:
        return self.root / "incoming" / client / f"{name}.{sha256[:16]}.part"

    @contextlib.contextmanager
    def locked(self, client: str, name: str, patience: float | None = None):
        """Have the segment `name` of `client` for this thread alone while the block runs.

        Every change of what the archive holds of a name is made under the lock of that name.
        Whoever decides by what the records or the archive say of the segment takes the lock
        before looking and keeps it until the change is made and written down, so that nobody
        changes the one between the look and the other. The thread that holds the lock may
        take it again.

        Every name has a lock of its own. A piece that arrives over a slow connection holds
        its lock for as long as it takes, and nobody who has another name in hand waits for
        it. A lock is forgotten with the last thread that holds it or waits for it.

        With `patience` it is waited for that many seconds at the most. Raises `TimeoutError` where
        another thread keeps the name for longer.
        """
        key = (client, name)
        with self._table:
            entry = self._locks.setdefault(key, [threading.RLock(), 0])
            entry[1] += 1
        try:
            if not entry[0].acquire(timeout=-1 if patience is None else patience):
                raise TimeoutError("it is being delivered at this moment")
            try:
                yield
            finally:
                entry[0].release()
        finally:
            with self._table:
                entry[1] -= 1
                if not entry[1]:
                    del self._locks[key]

    def received(self, client: str, name: str, sha256: str) -> int:
        """How many bytes of this upload have arrived."""
        _check(None, client, name, sha256)
        try:
            return self._part(client, name, sha256).stat().st_size
        except FileNotFoundError:
            return 0

    def append(self, client: str, name: str, sha256: str, offset: int, total: int,
               source: BinaryIO, length: int) -> int:
        """Add `length` bytes read from `source` to the upload, at `offset`.

        Returns the bytes now held. The piece must start exactly where the upload stands;
        otherwise nothing is written and the error carries where it stands, so that the client
        can go on from there. Nothing is written either of a piece that would leave less of the
        disk free than the reserve (`_room`).
        """
        _check(None, client, name, sha256)
        if not 0 < total <= MAX_SEGMENT_BYTES:
            raise ArchiveError("bad_size", "a segment has between 1 byte and 4 GiB")
        if length < 0 or offset < 0 or offset + length > total:
            raise ArchiveError("bad_range", "the piece does not lie within the segment")
        part = self._part(client, name, sha256)
        with self.locked(client, name):
            held = self.received(client, name, sha256)
            if offset != held:
                raise ArchiveError("out_of_step", f"the upload stands at {held}", received=held)
            part.parent.mkdir(parents=True, exist_ok=True)
            with self._room(length), open(part, "ab") as out:
                left = length
                while left:
                    block = source.read(min(_BLOCK, left))
                    if not block:
                        break
                    out.write(block)
                    left -= len(block)
                held += length - left
                if held == total:
                    # The last piece: make the file durable before it can be moved into place. One
                    # that the disk does not take is sent again from its first byte (`place`).
                    out.flush()
                    try:
                        files.sync(out.fileno(), through=True)
                    except OSError:
                        out.truncate(0)
                        raise
            # A connection that broke mid-piece leaves a shorter part, which is still a valid
            # place to continue from.
            return held

    @contextlib.contextmanager
    def _room(self, length: int):
        """Have room for a piece of `length` bytes while the block writes it. Raises
        `ArchiveError` where less than the reserve would be free after it.

        A piece that is being written for somebody else at that moment counts with all of its
        bytes: some are still to come, and a disk need not show at once what was written to it.
        So two pieces that each fit and do not fit together are not both taken.
        """
        with self._looking:
            if self.reserve:
                free = free_room(self.root / "incoming")
                if free - self._arriving - length < self.reserve:
                    raise ArchiveError("reserve", "the server takes this recording when there is "
                                       f"more room: {numbers(free, self.reserve)}")
            self._arriving += length
        try:
            yield
        finally:
            with self._looking:
                self._arriving -= length

    def spares(self, length: int) -> bool:
        """Whether the reserve stays free when `length` bytes that are not of a recording are
        written to the disk, beside the pieces that are being written now. Where the server keeps
        no room free, whether there is room for them at all."""
        with self._looking:
            return free_room(self.root) - self._arriving - length >= self.reserve

    def no_room(self) -> dict | None:
        """The free room and the reserve in bytes, `{"free": ..., "reserve": ...}`, while the
        server takes no recordings because of the reserve, and None while it takes them.

        The room is looked at anew each time. A recorder is refused from the moment on at which
        its next `PIECE` does not fit, and the server says so from then on: what is left over the
        reserve is seldom nothing at all. A smaller recording may still find room in it.
        """
        if not self.reserve:
            return None
        incoming = self.root / "incoming"       # made for the first piece that arrives
        free = free_room(incoming if incoming.is_dir() else self.root)
        return {"free": free, "reserve": self.reserve} if free - PIECE < self.reserve else None

    def verify(self, client: str, name: str, sha256: str, total: int) -> None:
        """Check that every byte of the upload has arrived and that they are the bytes that the
        client announced. Damaged ones are thrown away, and the upload begins again."""
        part = self._part(client, name, sha256)
        with self.locked(client, name):
            if self.received(client, name, sha256) != total:
                raise ArchiveError("incomplete", "the upload is not complete")
            found = hashlib.sha256()
            with open(part, "rb") as held:
                for block in iter(lambda: held.read(_BLOCK), b""):
                    found.update(block)
            if found.hexdigest() != sha256:
                files.remove(part)
                raise ArchiveError("checksum", "the bytes received are not the bytes announced",
                                   received=0)

    def place(self, job: str, client: str, name: str, sha256: str) -> Path:
        """Move an upload that was checked (`verify`) into the archive. Returns its path.

        A segment of this name that is already there is replaced: the client sends a name again
        only when its file changed after an earlier upload. The earlier one is gone then, so
        this is done once the records have taken the new one (`Store.record_segment`).

        Raises `OSError` where the disk does not take the file or its name. The file stays for
        whoever reads it meanwhile, and `size` does not know it until the client has sent it again.
        To ask the system a second time would not do: Linux says once that it could not write
        something, and takes it for written then.
        """
        _check(job, client, name, sha256)
        with self.locked(client, name):
            target = self.path(job, client, name)
            # The highest directory that is written out below. A try that failed can have made some
            # of them, so after one it is that of all recordings.
            there = (self.root if self._unwritten
                     else next(one for one in target.parents if one.is_dir()))
            target.parent.mkdir(parents=True, exist_ok=True)
            files.patiently(os.replace, self._part(client, name, sha256), target)
            self._unwritten.add((client, name))
            # The client is told next that the server has the file, and deletes its own. Before
            # the system has written the move to the disk, a loss of power takes it back. That
            # client can be another computer, so the drive of a Mac is waited for as well.
            files.patiently(files.write_out, target, True)
            # The new name is in the directory of the file, and that of a directory which was made
            # for it is in the one above. By the manual of Linux each needs a write of its own.
            # Windows opens no directory for that.
            if os.name == "posix":
                for directory in target.parents:
                    _write_out(directory)
                    if directory == there:
                        break
            self._unwritten.discard((client, name))
            return target

    def size(self, job: str, client: str, name: str) -> int | None:
        """The bytes of the complete segment `name` of `client` as the archive of `job` holds
        it now, None when its file is not there, or the disk has not taken it (`place`). The
        records say what was archived once; this says what is on the disk."""
        if (client, name) in self._unwritten:
            return None
        try:
            return self.path(job, client, name).stat().st_size
        except FileNotFoundError:
            return None

    def remove(self, job: str, client: str, name: str) -> int | None:
        """Delete the complete segment `name` of `client` from the archive of `job`.

        Returns the bytes this freed, or None when the file was not there. The directory of
        its day goes with the day's last file. Raises `OSError` when the file is there and
        cannot be deleted, as one that is open on Windows.
        """
        path = self.path(job, client, name)
        with self.locked(client, name):
            try:
                size = path.stat().st_size
                files.remove(path)
            except FileNotFoundError:
                size = None
        try:
            path.parent.rmdir()
        except OSError:
            pass   # the day has other segments, or its directory went before
        return size

    def drop(self, client: str, name: str, but: str | None = None) -> None:
        """Remove every upload of the segment `name` of `client` that was not finished, except
        the one of the bytes with the digest `but`. The digest is that of the segment's row,
        where there is one: of an upload of these bytes the move alone was cut off (`place`).
        Raises `OSError` as `remove` does."""
        _check(None, client, name)
        stays = self._part(client, name, but) if but is not None else None
        with self.locked(client, name):
            for part in _listed(self.root / "incoming" / client):
                if part.name.startswith(f"{name}.") and part != stays:
                    files.remove(part)

    def names(self, job: str, client: str, since: int, until: int) -> list[str]:
        """The segments of `client` of which there is something here, whatever the records say:
        a file in the directory of a day from the one of the moment `since` to the one of the
        moment `until`, an upload that was not finished, or a request that has the name in
        hand now.

        What such a request leaves here is there when it has ended, and whoever takes the
        lock of the name waits for that. The names in hand are read first: a request that ends
        before the directories are read has left its file by then.
        """
        _check(job, client)
        with self._table:
            found = {name for holder, name in self._locks if holder == client}
        found.update(part.name.rsplit(".", 2)[0]
                     for part in _listed(self.root / "incoming" / client))
        first, last = _day(since), _day(until)
        for day in _listed(self.root / "jobs" / job / "recordings" / client):
            if first <= day.name <= last:
                found.update(file.name for file in _listed(day))
        return sorted(name for name in found if ring.parse_name(name) is not None)


def numbers(free: int, reserve: int) -> str:
    """The free room and the reserve, as the sentences of the server give the two."""
    return (f"{free / GIGABYTE:.1f} GB are free on its disk, and it keeps "
            f"{reserve // GIGABYTE} GB free")


def free_room(directory: Path) -> int:
    """The bytes that are free on the file system which holds `directory`. The archive asks for
    them here and nowhere else."""
    return shutil.disk_usage(directory).free


def _day(moment: int) -> str:
    """The name of the directory for the segments that began on the day of `moment`, in UTC."""
    return datetime.fromtimestamp(moment, timezone.utc).strftime("%Y%m%d")


def _write_out(directory: Path) -> None:
    """Have the system write a directory, with the names in it, to the disk. A file system that
    does not do this for a directory refuses it at every try. That is passed over: a delivery that
    failed for it would never be taken, and its client would keep every recording. Raises `OSError`
    where the disk has not taken it."""
    try:
        handle = os.open(directory, os.O_RDONLY)
        try:
            files.sync(handle, through=True)
        finally:
            os.close(handle)
    except OSError as error:
        if error.errno in files.NOT_TAKEN:
            raise


def _listed(directory: Path) -> list[Path]:
    """What is in a directory, nothing where there is no such directory."""
    try:
        return list(directory.iterdir())
    except (FileNotFoundError, NotADirectoryError):
        return []


def ffmpeg_input(path: Path | str) -> list[str]:
    """The arguments that give `ffprobe` or `ffmpeg` one archived segment as its input.

    A paired computer decides what bytes an archived file holds, so neither program is left
    to find out what kind of file it has before it. A segment is Matroska and is read as
    nothing else, from a file and from nowhere else. Left to guess, both take a file that
    begins like a playlist for one, and open the files and addresses that it names.
    """
    return ["-f", "matroska", "-protocol_whitelist", "file", "-i", str(path)]


def begins(streams: list[dict]) -> dict[int, float]:
    """How many seconds after the first of them each sound stream of a segment begins, by the
    stream's index, from what ffprobe says of the streams (`index`, `codec_type`, `start_time`).

    The sides of a recording keep to one clock, and a microphone can take two seconds to give its
    first sound. ffmpeg hands out the samples of a stream from its first one on and says nothing of
    that time, so whoever counts samples puts as much silence in front of them. Nothing is to be put
    between them: in older recordings a side came late in the middle of a file, with late times, and
    has every sample all the same.

    A stream that says nothing of its beginning, or more than a segment lasts, begins with the
    first one here. A paired computer decides what its files say."""
    found = {}
    for stream in streams:
        if stream.get("codec_type") == "audio":
            try:
                found[stream.get("index")] = float(stream["start_time"])
            except (KeyError, TypeError, ValueError):
                found[stream.get("index")] = math.nan
    first = min(found.values(), default=0.0)
    return {index: at - first if at - first <= ring.PERIOD else 0.0
            for index, at in found.items()}


JPEG_COLORS = "out_color_matrix=bt601"
"""How a JPEG has its colors coded, in words of ffmpeg's filter `scale`.

A JPEG cannot say how it is coded, and every reader takes it for BT.601. Without these words ffmpeg
writes the colors into it as the film has them coded, which is another way in most films (seen with
ffmpeg 7.1 and 9.0). `scale` believes what a film says of itself, and takes one that says nothing
for BT.601."""


def _check(job: str | None, client: str, name: str | None = None,
           sha256: str | None = None) -> None:
    """Refuse anything that could name a place outside the archive.

    Each value is matched whole: the `$` of a pattern also stands before a line feed that
    ends the text, and a value with one after it is not the value.
    """
    if name is not None and ring.parse_name(name) is None:
        raise ArchiveError("bad_name", "not a segment name")
    if not _CLIENT.fullmatch(client):
        raise ArchiveError("bad_client", "not a client identifier")
    if job is not None and not _JOB.fullmatch(job):
        raise ArchiveError("bad_job", "not a job's short name")
    if sha256 is not None and not _SHA256.fullmatch(sha256):
        raise ArchiveError("bad_checksum", "SHA-256 is 64 lower-case hexadecimal digits")
