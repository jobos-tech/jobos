"""Store and forward: send finished segments to the server, then let the ring drop them.

A segment is sent once its writer has finished it, which the recorder's status and the ring tell
(`being_written`, `jobos.ring.closed`). It counts as delivered only when the server has said that
it holds the same bytes, by SHA-256, and when the file did not change while it was being sent.
Only then may it be removed here. If the server cannot be reached the ring simply keeps the
segments, up to the size the recorder allows it, and the next pass goes on where this one
stopped.
"""

from __future__ import annotations

import contextlib
import hashlib
import json
import logging
import math
import os
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable, Iterator, Mapping

from jobos import files, programs, ring
from jobos.client.api import Api, Refused
from jobos.client.recorder import listening

PIECE = 4 * 1024 * 1024
"""Bytes sent per request. A broken connection costs at most one piece."""

UNCLOSED_SECONDS = 1
"""A file that was last written no more than this many seconds after the second in its name
does not tell when the recording in it ended (`recording_end`)."""

PROBE_SECONDS = 20
"""How long ffprobe may take to read how much recording a file holds."""

_BLOCK = 1024 * 1024
_CHECKSUM_TRIES = 2

log = logging.getLogger("jobos.client")


class _DeletedThere(Exception):
    """The server keeps nothing of a segment, because its stretch was deleted there."""


class _DeletedHere(Exception):
    """A person is deleting a segment at this computer, so nothing more of it is sent."""


class _Unread(Exception):
    """The file of a segment cannot be read. `error` is the system's, which names the file."""

    def __init__(self, error: OSError):
        super().__init__(str(error))
        self.error = error


@dataclass
class Pass:
    """What one pass over the ring did."""

    sent: list[str] = field(default_factory=list)
    sent_bytes: int = 0
    removed: list[str] = field(default_factory=list)
    deleted: list[str] = field(default_factory=list)
    """Segments that the server did not take, because their stretch had been deleted there. They
    are deleted here too, and are in none of the other counts."""
    undeleted: list[str] = field(default_factory=list)
    """Those of which the same is so and that could not be deleted here. They are not sent, and are
    in none of the other counts either."""
    waiting: int = 0
    """Finished segments the server does not have yet and is to get."""
    aside: list[str] = field(default_factory=list)
    """Segments of an earlier pairing that were set aside. They are in none of the other counts."""
    unmoved: OSError | None = None
    """Why one of those could not be set aside, None where each was. It stays in the ring, is not
    sent, and the next pass tries it again."""
    unnoted: OSError | None = None
    """Why it could not be noted what the server has by now, None where it is noted."""
    unread: dict[str, OSError] = field(default_factory=dict)
    """Those of the waiting segments whose file could not be read when it was last tried, with the
    system's error, the one that was tried last at the end. On Windows another program can have one
    open for itself, and on any system a disk can fail at one."""


class Uploader:
    def __init__(self, api: Api, ring_dir: Path | str, state_file: Path | str,
                 clock: Callable[[], float] = time.time, piece: int = PIECE,
                 keep_seconds: float = 0.0, ffprobe: Callable[[], str] | None = None,
                 since: Callable[[], int] | None = None,
                 aside: Callable[[ring.Segment], bool] | None = None,
                 covered: Callable[[], set[str]] | None = None,
                 deleting: Callable[[str, int | None], bool] | None = None,
                 delete: Callable[[str], bool] | None = None,
                 kept: Callable[[], bool] | None = None):
        self.api = api
        self.ring_dir = Path(ring_dir)
        self.state_file = Path(state_file)
        self.clock = clock
        self.piece = piece
        self.keep_seconds = keep_seconds
        """How long a delivered segment stays in the ring before it is removed."""
        self.ffprobe = ffprobe
        """Names the `ffprobe` that reads how much a file holds, and is asked when a file has
        to be read. Without it no file is read, and the end of such a recording is not known."""
        self.since = since if since is not None else lambda: 0
        """Says from which second on the segments are those of the pairing that a pass sends for.
        One that began earlier was recorded under another pairing and is not sent. A pass that
        this raises an error for sends and removes nothing. Without it every segment is the
        pairing's."""
        self.aside = aside if aside is not None else lambda segment: False
        """Takes a segment of an earlier pairing out of the ring, and says whether it was set aside:
        one that holds nothing is removed. Raises `OSError` where the system does not let it.
        Without it such a segment stays in the ring."""
        self.covered = covered if covered is not None else set
        """Names the segments that a person is deleting at this computer. None of them is
        sent."""
        self.deleting = (deleting if deleting is not None
                         else lambda name, _ended: name in self.covered())
        """Says of the segment of this name, which ended in this second, whether a person is
        deleting it, also where its file has gone from the ring by now. It is asked before each
        request that a segment takes. Without it `covered` is asked."""
        self.delete = delete if delete is not None else lambda name: False
        """Deletes the segment of this name, because its stretch was deleted on the server, and
        says whether it is gone. Without it the segment stays, and the next pass asks again."""
        self.kept = kept if kept is not None else lambda: False
        """Says whether the ring is kept as it is now. While it is, a pass sends and takes nothing
        out, also one that had begun before. Without it the ring is not kept."""

    def run_once(self, budget_seconds: float | None = None,
                 quiet: float = ring.QUIET, done: Pass | None = None,
                 unread: Mapping[str, OSError] | None = None) -> Pass:
        """Send what is finished and not yet delivered; remove what is delivered.

        A segment counts as finished once its writer has ended, and the newest of a track that no
        recorder says it has open once it has not grown for `quiet` seconds (`ring.closed`). A
        caller that knows the recorder has ended passes 0, and nothing is waited for.

        With a budget the pass stops starting new segments once that much time has gone by, so
        that a large backlog does not keep the caller from its other duties; `waiting` says
        what is left. Raises `api.Unreachable` or `api.Refused` when the server stops the pass.
        Whatever was delivered before that is remembered.

        Where that cannot be written down, as on a full disk, the pass goes on all the same: what
        the server has leaves the ring, and that makes room. It raises the `OSError` once it is
        through. The next pass asks the server again about what is still in the ring, and the
        answer is that it has it.

        A segment that cannot be read waits, and the others are sent without it. `unread` is
        `Pass.unread` of the pass before. Those are tried after the others and in that order, the
        one that was tried last at the end, because a disk that fails can take as long as the
        budget to say so.

        What the pass does it writes into `done`. A caller that has to know that also where the
        pass raises something hands one in.

        A segment of an earlier pairing is neither sent nor said to wait (`since`). It is set
        aside in the time that is left. One that a deletion holds is left to that, and one that a
        recorder may have open is left where it is.
        """
        done = Pass() if done is None else done
        started = time.monotonic()
        since = self.since()
        delivered = self._delivered()

        def remember() -> None:
            try:
                self._remember(delivered)
                done.unnoted = None     # everything is written anew each time
            except OSError as error:
                done.unnoted = error

        # Asked before the listing, which then has every file that has ended as it was left.
        writing = being_written(self.ring_dir) if quiet else {}
        segments = ring.list_segments(self.ring_dir)
        present = {segment.name for segment in segments}
        gone = [name for name in delivered if name not in present]
        for name in gone:
            del delivered[name]
        if gone:
            remember()

        finished = ring.closed(segments, self.clock(), quiet, writing)
        # Sound first: it is small, and the server can work on it before the pictures arrive.
        before = unread or {}
        turn = {name: place for place, name in enumerate(before, 1)}
        finished.sort(key=lambda s: (turn.get(s.name, 0), s.track != ring.AUDIO, s.start, s.track))
        covered = self.covered()
        pending = [s for s in finished
                   if s.start >= since and delivered.get(s.name) != _mark(s)
                   and s.name not in covered and not self._holds_nothing(s)]
        earlier = [s for s in finished if s.start < since and delivered.get(s.name) != _mark(s)
                   and writing.get(s.track) != s.start]
        done.waiting = len(pending)
        done.unread = {s.name: before[s.name] for s in pending if s.name in before}

        def over() -> bool:
            return budget_seconds is not None and time.monotonic() - started >= budget_seconds

        for segment in pending:
            if over():
                break
            done.unread.pop(segment.name, None)
            if segment.name in self.covered():      # since this pass began
                done.waiting -= 1
                continue
            try:
                sent = self._send(segment)
            except _DeletedHere:
                done.waiting -= 1
                continue
            except _DeletedThere:
                (done.deleted if self._delete(segment) else done.undeleted).append(segment.name)
                done.waiting -= 1
                continue
            except _Unread as failed:
                done.unread[segment.name] = failed.error
                continue
            if sent:
                delivered[segment.name] = _mark(segment)
                done.sent.append(segment.name)
                done.sent_bytes += segment.size
                done.waiting -= 1
                remember()

        done.removed = self._remove(segments, finished, delivered)
        if done.removed:
            for name in done.removed:
                delivered.pop(name, None)
            remember()

        for segment in earlier:
            if over():
                break
            if self.deleting(segment.name, None):       # which looks for it in the ring
                continue
            try:
                if self._set_aside(segment):
                    done.aside.append(segment.name)
            except FileNotFoundError:
                pass       # deleted by the person, or pruned
            except OSError as error:
                done.unmoved = error
        if done.unnoted is not None:
            raise done.unnoted
        return done

    def _send(self, segment: ring.Segment) -> bool:
        """Deliver one segment. False when it changed under the upload or the bytes that
        arrived were not the bytes that were read here; the next pass takes it up again. Nothing
        more is sent of a file once it is seen to have changed. Raises `_DeletedThere` where the
        server says so in the place of taking it, `_DeletedHere` once a person is deleting it at
        this computer, and `_Unread` where the file cannot be read. A piece that is on its way at
        that moment still arrives."""
        path = self.ring_dir / segment.name
        # A loss of power leaves this file as the disk has it, and the server has it whole by then.
        # A shorter one would count as changed and be sent into the place of the whole one. So this
        # waits for the drive of a Mac as well. One that the system does not write out is sent all
        # the same.
        with contextlib.suppress(OSError):
            files.patiently(files.write_out, path, True)
        try:
            with _reading(path):
                before = os.stat(path)
                digest = _sha256(path)
        except FileNotFoundError:
            return False       # pruned by the recorder in the meantime
        total = before.st_size
        if not total:
            return False
        ended = self._ended(segment, before.st_mtime)

        stands = None
        checksum_failures = 0
        while stands is None:
            if self.deleting(segment.name, ended):
                raise _DeletedHere
            try:
                stands = self.api.upload_stands(segment.name, digest, total, ended)
            except Refused as refused:
                # The server held as many bytes as the file has, but other ones, left by
                # an earlier try, and has dropped them. This refusal counts as a try, as
                # the refusal of a piece does, and the question is asked again.
                if refused.error != "checksum":
                    raise
                checksum_failures += 1
                if checksum_failures >= _CHECKSUM_TRIES:
                    return False
        try:
            with _reading(path):
                source = open(path, "rb")
        except FileNotFoundError:
            return False       # deleted by the person, or pruned, since the question was asked
        with source:
            while not stands["complete"]:
                with _reading(path):
                    source.seek(stands["received"])
                    data = source.read(self.piece)
                if self.deleting(segment.name, ended):
                    raise _DeletedHere
                # Looked at after the read: what was read from a file that has changed can reach
                # beyond the bytes that were announced, and is not what the digest stands for.
                if not data or _state(os.fstat(source.fileno())) != _state(before):
                    return False
                try:
                    stands = self.api.upload_piece(segment.name, digest, total,
                                                   stands["received"], data, ended)
                except Refused as refused:
                    if refused.error == "out_of_step" and refused.received is not None:
                        stands = {"complete": False, "received": int(refused.received)}
                    elif refused.error == "checksum":
                        checksum_failures += 1
                        if checksum_failures >= _CHECKSUM_TRIES:
                            return False
                        stands = {"complete": False, "received": 0}
                    else:
                        raise
        # Such an answer says `complete` too, for a client that does not know the other word:
        # there is nothing more to send.
        if stands.get("deleted"):
            raise _DeletedThere
        try:
            after = os.stat(path)
        except FileNotFoundError:
            return True        # delivered, and pruned since
        return _state(after) == _state(before)

    def _ended(self, segment: ring.Segment, written: float) -> int | None:
        """When the recording in `segment` ended, None where nobody can tell (`recording_end`).
        `written` is when its file was last written."""
        return recording_end(self.ring_dir / segment.name, segment.start, written, self.ffprobe)

    def _delete(self, segment: ring.Segment) -> bool:
        """Delete a segment whose stretch was deleted on the server, the newest of its track as
        well. False where it could not be deleted, or the ring is kept. It is not noted as
        delivered. The log does not name it, because a name says when this computer recorded."""
        if self.kept():
            return False
        gone = self.delete(segment.name)
        log.info("the server had deleted the stretch of a recording, which "
                 + ("is deleted here as well" if gone else
                    "could not be deleted here; nothing of it is sent, and it is deleted as soon "
                    "as it can be"))
        return gone

    def _set_aside(self, segment: ring.Segment) -> bool:
        """Take a segment of an earlier pairing out of the ring (`aside`), unless it is kept."""
        return not self.kept() and self.aside(segment)

    def _remove(self, segments: list[ring.Segment], finished: list[ring.Segment],
                delivered: dict) -> list[str]:
        """Delete delivered segments, and those that hold nothing to deliver: a file without
        a byte, or with a header and no picture or sound after it.

        Only a finished segment that has a later one of its track goes. What a writer still
        wrote into a file that was removed would be lost, and one that holds nothing yet can get
        all of its pictures as its writer ends. The newest of a track is left alone even when it
        looks finished: a writer that was only held up, by a suspended computer for one, goes on
        writing the file it has open.

        A segment whose name is of a moment that has still to come is from before the clock was set
        back. It is no later one of the others, and goes as they do. How long ago it was recorded is
        told by its last write, and by nothing where that is a moment to come as well.
        """
        if self.kept():
            return []
        now = self.clock()
        newest: dict[str, int] = {}
        for segment in segments:
            if segment.start <= now:
                newest[segment.track] = max(newest.get(segment.track, 0), segment.start)
        removed = []
        for segment in finished:
            if segment.start == newest.get(segment.track):
                continue
            ended = segment.end if segment.start <= now else min(segment.mtime, now)
            is_delivered = (delivered.get(segment.name) == _mark(segment)
                            and now - ended >= self.keep_seconds)
            if is_delivered or self._holds_nothing(segment):
                try:
                    os.unlink(self.ring_dir / segment.name)
                except FileNotFoundError:
                    pass
                except OSError:
                    continue   # in use, on Windows; it goes on a later pass
                removed.append(segment.name)
        return removed

    def _holds_nothing(self, segment: ring.Segment) -> bool:
        return ring.holds_nothing(self.ring_dir / segment.name)

    def _delivered(self) -> dict[str, list[int]]:
        found = files.read_json(self.state_file, default={})
        return found if isinstance(found, dict) else {}

    def _remember(self, delivered: dict) -> None:
        """Note what is delivered, for the segments that are still there. One can have been
        deleted by a person since this pass read the note, and is not to be named again."""
        files.write_json(self.state_file, {name: mark for name, mark in delivered.items()
                                           if os.path.exists(self.ring_dir / name)})


def open_files(status: object) -> dict[str, int]:
    """For each track the start of the segment that a recorder has open, as this status says it
    (`writing`, by `supervisor.Writer.writing`). A track of which it names no file is missing, and
    so is each where the status lacks the word or has one that is not understood."""
    said = status.get("writing") if isinstance(status, dict) else None
    names = said.values() if isinstance(said, dict) else ()
    return dict(filter(None, (ring.parse_name(name) for name in names if isinstance(name, str))))


def being_written(ring_dir: Path) -> dict[str, int]:
    """For each track the start of the segment that the recorder of the ring has open, as the
    status in the ring says it (`open_files`).

    A track that is missing is one of which nothing is known: no writer has a file of it open,
    the recorder is an older one whose status lacks the word, or its status is at another place
    or cannot be read. Nothing is taken from the status of a recorder that no longer runs. It can
    name a file for ever that nobody writes.
    """
    from jobos.client import describe       # which uses this module itself
    from jobos.client.recorder import supervisor

    try:
        status = files.read_json(ring_dir / "status.json")
        found = open_files(status)
        runs = found and describe.runs(status, time.time(), supervisor.claimed(ring_dir))
    except OSError:
        return {}
    return found if runs else {}


def delivered(ring_dir: Path | str, state_file: Path | str) -> set[str]:
    """The names of the segments in the ring that a server has confirmed as they are now."""
    marks = files.read_json(state_file, default={})
    if not isinstance(marks, dict):
        return set()
    return {segment.name for segment in ring.list_segments(ring_dir)
            if marks.get(segment.name) == _mark(segment)}


@contextlib.contextmanager
def _reading(path: Path) -> Iterator[None]:
    """Raise `_Unread` where the system does not let the file at `path` be read in this block. That
    the file has gone stays the error that it is. Only what reads the file belongs in the block:
    another error of the system, as at the list of the deletions, has to end the pass."""
    try:
        yield
    except FileNotFoundError:
        raise
    except OSError as error:
        if error.filename is None:
            error.filename = str(path)      # an open file that cannot be read is not named
        raise _Unread(error) from error


def cannot_read(path: Path) -> OSError | None:
    """Why the recording at `path` cannot be read at this moment, None where it can or is gone."""
    try:
        with _reading(path), open(path, "rb") as file:
            file.read(1)
    except FileNotFoundError:
        pass
    except _Unread as failed:
        return failed.error
    return None


def recording_end(path: Path | str, start: int, written: float,
                  ffprobe: Callable[[], str] | None = None) -> int | None:
    """When the recording in the segment at `path` ended, in whole seconds since 1970. It began
    at `start`, its file was last written at `written`, and `ffprobe` is what `Uploader.ffprobe`
    is.

    A writer closes a file when it ends or when the next file begins, so the last write
    is where the recording in the file ends. Only where the computer slept with the file open
    is it not: the writer closes the file after the wake, and nothing was recorded in between.
    So the length that a closed file says of itself (`listening.length`) counts where it ends
    more than `ring.LATE_SECONDS` before the last write. By less than that the end of any file
    can be off, and a pause that is no longer is none in the server's timeline either.

    A file that was never closed need not have
    been given that time. Windows writes it when the file is closed, so after a loss of
    power the file has the time at which it was made. A last write that is no later than
    a second after the second in the file's name is therefore not taken for the end: the
    file is read, and the recording ends where its packets do.

    Where they cannot be read, nobody knows the end, and it is None. The recording can then
    reach as far as its period lets it (`ring.may_hold`). The time of the file would say that
    it holds nothing of the minutes after its beginning, and a deletion of those minutes
    would leave it out.
    """
    if written > start + UNCLOSED_SECONDS:
        length = listening.length(path)
        if length is not None and 0 <= length < written - start - ring.LATE_SECONDS:
            return start + math.ceil(length)
        return int(written)
    seconds = None if ffprobe is None else recorded_seconds(path, ffprobe())
    return None if seconds is None else start + math.ceil(seconds)


def recorded_seconds(path: Path | str, ffprobe: str) -> float | None:
    """How many seconds of recording the file at `path` holds: the latest moment that a
    packet of any of its streams reaches. None where `ffprobe` is not there, fails, takes
    longer than `PROBE_SECONDS` or finds no packet.

    The packets are read because a file that was never closed does not say its length.
    """
    command = [ffprobe, "-v", "error", "-show_entries", "packet=pts_time,duration_time",
               "-of", "json", str(path)]
    try:
        # A complaint about a file names its path, in an encoding that need not be the one
        # of this computer. Nothing here reads it.
        done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=PROBE_SECONDS, **programs.quiet())
        packets = json.loads(done.stdout).get("packets", []) if done.returncode == 0 else []
        return max((float(packet["pts_time"]) + float(packet.get("duration_time", 0))
                    for packet in packets if "pts_time" in packet), default=None)
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def _mark(segment: ring.Segment) -> list[int]:
    """What identifies the file that was delivered: a segment that changed afterward no longer
    matches and is sent again."""
    return [segment.size, int(segment.mtime * 1_000_000)]


def _state(info: os.stat_result) -> tuple[int, int]:
    """What tells whether a file has changed between two looks at it. A writer that appends to it
    moves its size also where Windows does not move the time while the file is open."""
    return info.st_size, info.st_mtime_ns


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as source:
        for block in iter(lambda: source.read(_BLOCK), b""):
            digest.update(block)
    return digest.hexdigest()
