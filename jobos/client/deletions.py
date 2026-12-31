"""Deleting what this computer recorded in a stretch of time, here and on its server.

A deletion is an entry of `deletions.json` in the state directory. It is written before anything
is removed and kept until nothing is left to do of it and a server has carried it out
(`Deletion.over`). So neither a command that is broken off nor a server that is away leaves a
deletion half done, and as long as it is kept no pass of the uploader delivers a recording that
holds a moment of the stretch (`covered`). A recording can turn up when everything was done, as on a
volume that was away: it is removed then. A server that has deleted the stretch turns it away. Of a
deletion that no server has carried out only this list knows, so that one stays on it for good.

Two things are to do, and neither waits for the other. What is still on this computer is removed
(`delete`), and the server of the pairing that the deletion was made for is asked to delete the
same stretch (`ask`). `jobos client delete` does both at once. The upload loop goes on with what
is left, at the start of each of its passes (`go_on`).

A recorder that writes a recording of the stretch is made to close it by a pause. The flag of that
pause holds the deletion's identifier, so the loop can end it where the command is gone, and nobody
ends the person's own with it.

A recorder goes by the settings that it was started with. Where they name another directory by now,
what it records is in neither of the places that a deletion looks into (`out_of_reach`). It is left
there, and the deletion is not finished until the settings name that directory again.

A stretch can have been deleted on the server alone. Its recordings are then removed here as they
are about to be delivered. Those that were delivered before go at once where the server runs on this
computer (`remove_deleted_there`). The list also names those of both that the system does not remove
at once (`remove_named`).
"""

from __future__ import annotations

import contextlib
import errno
import math
import os
import re
import secrets
import time
from dataclasses import MISSING, asdict, dataclass, fields, replace
from pathlib import Path
from typing import Iterable, Iterator, get_args, get_type_hints

from jobos import autostart, files, own_files, paths, ring
from jobos.client import front_log, pairing, run
from jobos.client.api import Api, Refused, Unreachable
from jobos.client.uploader import UNCLOSED_SECONDS, recording_end

WAITING, DONE, CLOSED = "waiting", "done", "closed"
"""How the request to the server stands: it was not answered so far, or not now; the server has
carried it out; or the server refused it for good."""

FOR_GOOD = ("not_allowed", "too_old", "bad_stretch", *run.ENDED)
"""The server's words for a refusal that no later try changes: it lets no computer delete, or no
stretch that begins so early; the stretch is none; or the pairing has ended."""

NOT_SERVED = "not_served"
"""The reason noted for a server that does not know the request, as that of an older JobOS."""

OWNERS = "stays there until its owner deletes it"
"""What becomes of the recordings that a server has where it has refused a deletion for good."""

UNPAIRED = "unpaired"
"""The reason noted where the pairing that a deletion was made for is no longer in force here. The
token to ask with went with it, whether or not the server knows that it has ended."""

SAID_SECONDS = 7 * 86400
"""For how long the person is told that the server has refused a deletion for good."""

AT_WORK_SECONDS = 60
"""How long the upload loop leaves a deletion to the command that asked for it. That one waits for
the recorder and for the server in this time. One that is older and not finished was broken off,
or has to be repeated."""

CLOSE_SECONDS = 20
"""How long the recorder is given to close its files for a deletion. It looks for a pause every
few seconds, and then ends its writers."""

LOOK_SECONDS = 5.0
"""How long a server is waited for that is asked what it would delete."""

LOCK_SECONDS = 5.0
"""How long a program waits for another one that writes the entries, which takes it a moment."""

_IDENTIFIER = re.compile("[0-9a-f]{32}")


class Unreadable(OSError):
    """The list of the deletions is there and cannot be read. It names the file, as an error of the
    system does. Nobody knows then what must not be delivered, so whoever meets this one sends and
    removes nothing, and nobody writes the file."""


def deletions_file(dirs: paths.Dirs) -> Path:
    return dirs.state / "deletions.json"


@dataclass(frozen=True)
class Deletion:
    """One deletion, and what is left to do of it."""

    id: str
    """32 hexadecimal digits. The server knows a request that is repeated by them."""
    first: int
    last: int | None
    """The stretch that was asked for, in seconds since 1970: from the second `first` up to and
    not including `last`. None for one that reaches to the present, until its command has seen where
    it ends. Where the command is gone before that, it ends at the moment `asked` (`_with_its_end`).
    An end that is written down stays (`note`)."""
    asked: int
    """When it was asked for, by this computer's clock."""
    server: str | None = None
    client: str | None = None
    job: dict | None = None
    """The pairing that it was made for: the server's address, this computer's identifier there
    and the job. None on a computer that was not paired."""
    here: bool = True
    """Whether something of the stretch may still be on this computer."""
    shut: bool = False
    """Whether every recording of the stretch was found to be closed by its writer. None begins in a
    stretch that is over, so nobody writes to one any more, be it the newest of its track."""
    request: str | None = None
    """How the request to the server stands, None where there is no server to ask."""
    answer: dict | None = None
    """What the server answered last, where it has carried out the deletion. While that says that
    something is left to be removed there (`unfinished`), the request waits and is repeated."""
    reason: str | None = None
    words: str | None = None
    """Why a request is `CLOSED`: the server's word for it (`FOR_GOOD`), `NOT_SERVED` or
    `UNPAIRED`, and the server's sentence for a person."""
    closed: int | None = None
    """When it was closed, by this computer's clock."""
    names: list | None = None
    """The files that it removes, where the server had deleted their stretch and this computer could
    not remove them at once (`remove_named`). Such an entry covers these files alone, whatever they
    hold: it has no stretch, and `first` and `last` are both 0. None for every other one."""

    def unfinished(self) -> bool:
        """Whether something is left to do, as far as is known. Another recording of the stretch
        can turn up after that."""
        return self.here or self.request == WAITING

    def over(self) -> bool:
        """Whether it leaves the list: nothing is left to do of it, and its server has deleted the
        stretch and turns away whatever of it still turns up. No server does that for one that was
        refused, or that a computer without a pairing has made, and nobody but the list would know
        then what the person has had deleted."""
        return not self.unfinished() and (self.request == DONE or self.names is not None)

    def is_said(self, now: float) -> bool:
        """Whether the person is told that the server has refused it for good: for some days, and as
        long as something is still here."""
        return self.request == CLOSED and (self.here or now - (self.closed or 0) < SAID_SECONDS)

    def is_silent(self, now: float) -> bool:
        """Whether the person is told nothing of it any more, unless something of it is found here.
        It is on the list only so that what turns up is removed."""
        return not (self.unfinished() or self.is_said(now))

    def refusal(self) -> str:
        """Why the server has refused it for good (`_refusal`)."""
        return _refusal(self.reason, self.words)

    def of(self, current: pairing.Pairing | None) -> bool:
        """Whether it was made for the pairing `current`."""
        return current is not None and (self.server, self.client) == (current.server,
                                                                      current.client)


_FIELDS = [field.name for field in fields(Deletion)]
_NEEDED = {field.name for field in fields(Deletion) if field.default is MISSING}
_KINDS = {name: get_args(kind) or (kind,) for name, kind in get_type_hints(Deletion).items()}
"""For each field of an entry the types that its value can have."""


# -- the entries ---------------------------------------------------------------------------

def _refusal(reason: str | None, words: str | None) -> str:
    """Why a server refuses a deletion for good, as the end of a sentence that says that it does not
    delete the stretch, and what that means for its recordings."""
    if reason == NOT_SERVED:
        why = ": its JobOS is an older one, which cannot delete a stretch"
    elif reason == UNPAIRED:
        why = ": this computer is no longer paired with it"
    elif reason in run.ENDED:
        why = f": {run.ENDED[reason]}"
    else:
        why = f" and says: {words}"
    return f"{why}. What it has of that time {OWNERS}."


def entries(dirs: paths.Dirs) -> list[Deletion]:
    """The deletions that are kept, in the order in which they were asked for. Without a file there
    are none. Raises `Unreadable` where there is one that cannot be read or that does not hold a
    list of whole entries, and where a link on the way to it leads to nothing, as one to a disk that
    is not attached: nobody can tell then what is on the list. A field that this JobOS does not know
    is passed over."""
    path, nothing = deletions_file(dirs), object()
    try:
        found = files.read_json(path, default=nothing)
        if found is nothing:
            if not os.path.exists(path):
                there = next(one for one in (path, *path.parents) if os.path.lexists(one))
                if not os.path.exists(there):
                    raise FileNotFoundError(
                        errno.ENOENT, f"{there} is a link to {os.path.realpath(there)}, and "
                                      "nothing is found there")
                return []
            # It is no JSON, or another program has written the first one since.
            found = files.read_json(path)
    except OSError as error:
        raise Unreadable(error.errno, error.strerror, str(path)) from error
    if not isinstance(found, list) or not all(_is_whole(one) for one in found):
        raise Unreadable(errno.EINVAL, "it does not hold a list of deletions", str(path))
    return [Deletion(**{name: one[name] for name in _FIELDS if name in one}) for one in found]


def _is_whole(one: object) -> bool:
    """Whether `one` is an entry as `_write` writes them: an object with every field that has no
    default, and each of its fields of its kind. By one that is not, something else would be
    removed than what a person asked for, or nothing. `type` is asked and not `isinstance`, for
    which true and false are numbers."""
    return (isinstance(one, dict) and _NEEDED <= one.keys()
            and all(type(one[name]) in _KINDS[name] for name in _FIELDS if name in one)
            and _IDENTIFIER.fullmatch(one["id"]) is not None
            and one.get("request") in (None, WAITING, DONE, CLOSED)
            and all(isinstance(name, str) for name in one.get("names") or ()))


def as_they_stand(dirs: paths.Dirs) -> list[Deletion]:
    """`entries` for a person who asks now, with `here` as a look at the recordings answers it. The
    entry says what was so when the deletion was last gone on with. Its recordings can have gone
    since: `jobos client leave --delete-recordings` deletes every one in the ring. And one can have
    turned up. Those out of reach are still here as well (`out_of_reach`). Where the ring is not
    found, no look answers it, and what the entry says stands. A stretch to the present whose
    command is gone ends where `go_on` will let it end (`_with_its_end`)."""
    unknown = pairing.ring_unknown(dirs)
    kept = [entry if entry.last is not None or _at_work(entry) else
            replace(entry, last=entry.asked) for entry in entries(dirs)]
    looked = places(dirs) if kept else []
    return [replace(entry, here=entry.here and unknown is not None or bool(
                held_for(dirs, entry, entry.shut, looked) or windows(dirs, entry)
                or out_of_reach(dirs, entry.first, entry.last, entry.shut)))
            for entry in kept]


def waiting(dirs: paths.Dirs) -> list[Deletion]:
    """The deletions whose request to the server waits."""
    return [entry for entry in entries(dirs) if entry.request == WAITING]


def add(dirs: paths.Dirs, first: int, last: int | None,
        current: pairing.Pairing | None) -> Deletion:
    """Write down that the stretch from `first` to `last` is to be deleted here and on the server
    of `current`, the pairing that is in force. From now on nothing of it is delivered but a piece
    of a recording that is on its way at this moment."""
    whose = {} if current is None else {"server": current.server, "client": current.client,
                                        "job": current.job, "request": WAITING}
    return _write_down(dirs, Deletion(secrets.token_hex(16), first, last, int(time.time()),
                                      **whose))


def _write_down(dirs: paths.Dirs, made: Deletion) -> Deletion:
    """Put `made` into the list, as its last entry."""
    with _alone(dirs):
        _write(dirs, [*entries(dirs), made])
    return made


def pauses(whose: str | None) -> bool:
    """Whether the pause that has this text (`pairing.whose_pause`) was made for a deletion."""
    return whose is not None and _IDENTIFIER.fullmatch(whose) is not None


def note(dirs: paths.Dirs, entry: Deletion, **changed) -> Deletion:
    """Change these fields of `entry`, and return it as it is now. What another program has
    changed of it since it was read stays, and so does the end of its stretch once there is one:
    the server may have been asked for it. An entry that is kept no longer is not brought back, and
    one that is `over` is dropped."""
    with _alone(dirs):
        known = entries(dirs)
        stands = next((one for one in known if one.id == entry.id), entry)
        if stands.last is not None:
            changed.pop("last", None)
        now = replace(stands, **changed)
        kept = [now if one.id == entry.id else one for one in known]
        if kept != known:
            _write(dirs, kept)
    return now


def _write(dirs: paths.Dirs, kept: list[Deletion]) -> None:
    files.write_json(deletions_file(dirs), [asdict(one) for one in kept if not one.over()])


@contextlib.contextmanager
def _alone(dirs: paths.Dirs) -> Iterator[None]:
    """Let no other program write the entries while the block runs. The command and the upload
    loop are two programs, and a deletion that one of them wrote must not be lost under what the
    other had read before.

    The lock is the one that a recorder takes on its ring, taken on a directory of its own. The
    system gives it up when the process ends, however it ends.
    """
    from jobos.client.recorder import AlreadyRunning, supervisor

    directory = files.private_dir(dirs.state / "deletions")
    until = time.monotonic() + LOCK_SECONDS
    while True:
        try:
            held = supervisor.claim(str(directory))
            break
        except AlreadyRunning:
            if time.monotonic() >= until:
                raise OSError(errno.ETIMEDOUT, "another program holds it",
                              str(deletions_file(dirs))) from None
        time.sleep(0.25)
    with held:
        yield


# -- the recordings on this computer -------------------------------------------------------

@dataclass(frozen=True)
class Held:
    """A recording on this computer that holds a moment of a stretch."""

    path: Path
    start: int
    ended: int | None
    """The second in which it ended. None for the newest of its track in the ring while its writer
    may have it open, and for one whose end cannot be read (`uploader.recording_end`)."""
    written: float
    """When its file was last written."""
    size: int
    job: str | None = None
    """The job that it was made for, where it was set aside when this computer was paired anew."""

    @property
    def until(self) -> int:
        """The second in which it ends as far as its file tells now, or, where that tells nothing,
        the last one that it can reach."""
        if self.ended is not None:
            return self.ended
        if self.written > self.start + UNCLOSED_SECONDS:
            return int(self.written)
        return ring.period_end(self.start) + ring.LATE_SECONDS


@dataclass(frozen=True)
class Cleared:
    """What became of the recordings of a stretch on this computer."""

    entry: Deletion
    """The deletion as it stands now."""
    removed: list[Held]
    """Those that this program removed, and none that had gone by another road."""
    kept: list[Held]
    """Those that a writer may have open."""
    failed: list[tuple[Held, OSError]]
    """Those that the system did not remove, each with its error."""
    beyond: list[Held]
    """Those that are `out_of_reach`."""
    unknown: str | None = None
    """Why nobody can tell what is still here, where the ring is not found
    (`pairing.ring_unknown`)."""
    log: bool = False
    """Whether something of the log of the windows went as well."""
    paused: bool = False
    """Whether recording was paused for it. That pause goes on where something is kept, and has
    ended otherwise. The person can have ended it before, or made it their own."""


def places(dirs: paths.Dirs) -> list[tuple[Path, list[ring.Segment], str | None]]:
    """The ring, and behind it each directory of recordings that were set aside when this computer
    was paired anew: with what is in it, oldest first, and the job that it was made for. A look at a
    large ring takes its time, and refused deletions stay on the list for good. Whoever holds
    several of them against the recordings hands this to `held_for` and looks once."""
    # The name of one that was set aside is the moment at which it was made and the job, with a
    # hyphen between them.
    found = [(pairing.ring_dir(dirs), None),
             *((directory, directory.name.partition("-")[2]) for directory in _aside(dirs))]
    return [(directory, ring.list_segments(directory), job) for directory, job in found]


def held(dirs: paths.Dirs, first: int, last: int | None = None, closed: bool = False,
         looked: list | None = None) -> list[Held]:
    """The recordings that hold a moment from `first` up to `last`, or from `first` on where
    `last` is None, in the order in which they begin: those of the ring and those that were set
    aside. `looked` is what `places` has found, for a caller that has asked it.

    A recording ends where the server would be told that it does. One that may still be open has
    no known end (`ring.may_hold`): the newest of each track in the ring, unless `closed` says that
    no writer has a file open. Nor has one whose file does not tell it, and that one is treated as
    one that may be open.
    """
    (root, segments, _), *aside = places(dirs) if looked is None else looked
    found = _in_a_ring(root, segments, first, last, closed)
    for directory, segments, job in aside:
        found += _of(directory, segments, set(), first, last, job)
    return sorted(found, key=lambda one: (one.start, one.path.name))


def out_of_reach(dirs: paths.Dirs, first: int, last: int | None = None,
                 closed: bool = False) -> list[Held]:
    """The recordings that hold a moment of the stretch, which is told as `held` is told it, and
    that no deletion removes: those in the directory that the recorder records into while its
    settings name another one (`pairing.earlier_ring`)."""
    at = pairing.earlier_ring(dirs)
    return [] if at is None else _in_a_ring(at, ring.list_segments(at), first, last, closed)


def held_for(dirs: paths.Dirs, entry: Deletion, closed: bool = False,
             looked: list | None = None) -> list[Held]:
    """The recordings on this computer that `entry` is to remove: those that hold a moment of its
    stretch (`held`), or those that it names, in the ring or set aside. `looked` is as in `held`."""
    if entry.names is None:
        return held(dirs, entry.first, entry.last, closed, looked)
    return [Held(directory / segment.name, segment.start, None, segment.mtime, segment.size)
            for directory, segments, _job in (places(dirs) if looked is None else looked)
            for segment in segments if segment.name in entry.names]


def covered(dirs: paths.Dirs) -> set[str]:
    """The names of the recordings in the ring that a deletion of the list holds. No pass delivers
    one of them, whichever pairing the deletion was made for, and also where it was finished before
    the recording turned up. One that is finished has found that no writer has a recording of its
    stretch open. So the newest of a track that ended before the stretch is none of them then, and
    does not wait until the deletion leaves the list."""
    kept, root = entries(dirs), pairing.ring_dir(dirs)
    segments = ring.list_segments(root) if kept else []
    return {name for entry in kept
            for name in (entry.names if entry.names is not None else
                         [one.path.name for one in _in_a_ring(
                             root, segments, entry.first, entry.last, not entry.unfinished())])}


def still_to_remove(dirs: paths.Dirs) -> set[str]:
    """The names of the recordings in the ring that a deletion of the list is to remove, on a
    computer that is not paired. Nobody records there, so each recording has its own end, and none
    is among them only because it may be open, as in `covered`."""
    looked, root = places(dirs), pairing.ring_dir(dirs)
    return {one.path.name for entry in as_they_stand(dirs)
            for one in held_for(dirs, entry, True, looked) if one.path.parent == root}


def holds(dirs: paths.Dirs, name: str, ended: int | None) -> bool:
    """Whether a deletion of the list holds the recording `name`, which ended in the second `ended`
    (`ring.may_hold`), for whoever is sending it and asks before each piece.

    `covered` does not answer that. It names what is in the ring, and the file can be gone from
    there: the uploader has it open and could send it to its end all the same. It also goes through
    the ring for each deletion, which takes some tenths of a second where there are many of both.
    This reads the list alone. A deletion that is done has left the list, and its server turns away
    what still comes."""
    start = ring.parse_name(name)[1]
    return any(name in entry.names if entry.names is not None else
               ring.may_hold(start, ended, entry.first,
                             math.inf if entry.last is None else entry.last)
               for entry in entries(dirs))


def stretches(dirs: paths.Dirs) -> list[tuple[float, float]]:
    """The stretches of the deletions on the list, each from its first moment up to its last, for
    the log of the windows. Nothing of them is sent (`run.send_windows`)."""
    return [_stretch(entry) for entry in entries(dirs) if entry.names is None]


def _stretch(entry: Deletion) -> tuple[float, float]:
    return entry.first, math.inf if entry.last is None else entry.last


def windows(dirs: paths.Dirs, entry: Deletion,
            recordings: Iterable[Held] = ()) -> list[front_log.Written]:
    """The files of the log of the windows that go with `entry`: those that may hold a moment of its
    stretch, or of one of these `recordings`. Each covers a period of the recording at the most and
    goes whole, as a recording does. A program that still writes one begins another."""
    spans = [_stretch(entry)] if entry.names is None else []
    spans += [(one.start, one.until + 1) for one in recordings]
    return [file for file in front_log.written(run.windows_dir(dirs))
            if any(file.holds(*span) for span in spans)]


def _aside(dirs: paths.Dirs) -> list[Path]:
    """The directories of the recordings that were set aside when this computer was paired anew."""
    try:
        return sorted(path for path in run.set_aside_dir(dirs).iterdir() if path.is_dir())
    except (FileNotFoundError, NotADirectoryError):
        return []


def _in_a_ring(root: Path, segments: list[ring.Segment], first: int, last: int | None,
               closed: bool = False) -> list[Held]:
    # They come oldest first, so the last of each track stands.
    newest = {} if closed else {segment.track: segment.name for segment in segments}
    return _of(root, segments, set(newest.values()), first, last)


def _of(directory: Path, segments: list[ring.Segment], maybe_open: set[str], first: int,
        last: int | None, job: str | None = None) -> list[Held]:
    """Those of `segments`, which lie in `directory`, that hold a moment of the stretch."""
    found = []
    for segment in segments:
        if last is not None and segment.start >= last:
            break       # they come oldest first, and most stretches are older than the whole ring
        if (segment.name not in maybe_open
                and segment.start + UNCLOSED_SECONDS < segment.mtime < first):
            continue    # it ended by then, and no file has to be opened to say so
        path = directory / segment.name
        ended = None if segment.name in maybe_open else recording_end(
            path, segment.start, segment.mtime, run._ffprobe)
        if ring.may_hold(segment.start, ended, first, math.inf if last is None else last):
            found.append(Held(path, segment.start, ended, segment.mtime, segment.size, job))
    return found


def being_written(found: list[Held]) -> bool:
    """Whether a recorder may be writing one of `found` now. Where it cannot be told whether a
    recorder runs, one is taken to."""
    if all(one.ended is not None for one in found):
        return False
    try:
        return autostart.runs("client") and not _records_elsewhere(paths.dirs())
    except OSError:
        return True


def _records_elsewhere(dirs: paths.Dirs) -> bool:
    """Whether the recorder that runs was started by other settings, into a ring that is looked at
    no more. It has none of the recordings open that are found by the settings of now, and
    `run.closed_for_a_pause`, which looks into the default ring as well, would not see it close its
    own."""
    at = pairing.earlier_ring(dirs)
    return at is not None and os.path.realpath(at) != os.path.realpath(dirs.data / "ring")


def delete(dirs: paths.Dirs, entry: Deletion) -> Cleared:
    """Remove what this computer holds of the stretch of `entry`, for the command that has just
    written that down (`add`). The request to the server is for `ask`.

    Where a recorder may be writing a recording of the stretch, recording is paused in the name of
    this deletion until the recorder has closed its files. A pause that is there already is left as
    it is, and one that was made here ends then, unless the person has made it their own.

    A stretch that reaches to now ends where the pause that was made here has closed the files, so
    that what was recorded while the command waited goes as well. The recording that begins after
    that pause is named by no earlier second than that. In every other case it ends at the moment
    of asking.

    A recording that the system does not remove, because another program has it open, does not
    keep recording paused: no writer has it open any more. The entry notes that (`Deletion.shut`)
    and covers the recording, and the upload loop removes it once it is free.

    A recorder that does not close its files within `CLOSE_SECONDS`, or that is allowed to record
    again before it has, keeps the newest of each track. The entry stays then, and so does the
    pause: nothing of the stretch is delivered, and the upload loop removes it once the files are
    closed, and ends the pause (`go_on`). For an encoder that does not end, the pause lasts no
    longer than `AT_WORK_SECONDS` (`_end_a_pause_left_behind`).
    """
    found = held(dirs, entry.first, entry.last)
    maybe_open = any(one.ended is None for one in found)
    waits = being_written(found)
    try:
        paused = waits and pairing.pause_for(dirs, entry.id)
        closed = _closed_in_time(dirs) if waits else maybe_open
        if entry.last is None:
            entry = note(dirs, entry, last=int(time.time()) if paused and closed else entry.asked)
        cleared = clear(dirs, entry, closed)
    except BaseException:
        pairing.end_pause_of(dirs, entry.id)
        raise
    if not cleared.kept:
        pairing.end_pause_of(dirs, entry.id)
    return replace(cleared, paused=paused)


def _closed_in_time(dirs: paths.Dirs) -> bool:
    """Wait until the recorder has closed its files for the pause that is in force. False where
    it has not after `CLOSE_SECONDS`, and at once where that pause has ended."""
    until = time.monotonic() + CLOSE_SECONDS
    while not run.closed_for_a_pause(dirs):
        if time.monotonic() >= until or not pairing.paused_flag(dirs).exists():
            return False
        time.sleep(0.25)
    return True


def clear(dirs: paths.Dirs, entry: Deletion, closed: bool) -> Cleared:
    """Remove from this computer what `entry` is to remove (`held_for`), and note what is left of
    it. The log of the windows of that time goes too (`windows`).

    `closed` says that no writer has a file open, because no recorder runs or because recording
    is paused and the recorder has closed its files. Every recording has its own end then, and one
    that ended before the stretch stays also where it is the newest of its track. Where nothing
    says so, and it was not so before (`Deletion.shut`), the newest recording of each track counts
    to the end of its period and is kept: whoever writes it goes on writing, on some systems into a
    file that has no name any more. It stays covered by the entry.

    What is left is what a second look finds. Another program can have moved a recording since the
    first, as pairing a computer anew does. Where the ring is not found, neither look tells
    anything, and the entry stays as it is for whoever finds it. It also stays while something of
    the stretch is out of reach (`out_of_reach`), and nobody has seen that closed.
    """
    # What a feeder left that was ended while it wrote which application is in front. It is of no
    # use to anybody, so it goes with every deletion.
    own_files.remove_unfinished(run.windows_dir(dirs) / "now.json",
                                0 if closed else own_files.WRITE_SECONDS)
    closed = closed or entry.shut
    removed, failed = [], []
    going = [one for one in held_for(dirs, entry, closed) if one.ended is not None or closed]
    log, gone = windows(dirs, entry, going), False
    for one in going:
        try:
            if files.remove(one.path):
                removed.append(one)
        except OSError as error:
            failed.append((one, error))
    for one in log:
        with contextlib.suppress(OSError):  # or else at the next pass, if it is of the stretch
            gone = files.remove(one.path) or gone
    _forget_the_gone(dirs)
    left, unknown = held_for(dirs, entry, closed), pairing.ring_unknown(dirs)
    beyond = out_of_reach(dirs, entry.first, entry.last, entry.shut)
    kept = [one for one in left if one.ended is None and not closed]
    entry = note(dirs, entry,
                 here=bool(left or beyond or windows(dirs, entry)) or unknown is not None,
                 shut=entry.shut or not kept and not beyond and unknown is None)
    return Cleared(entry, removed, kept, failed, beyond, unknown, gone)


def remove_named(dirs: paths.Dirs, name: str) -> bool:
    """Remove the recording `name` from the ring, because the server has deleted its stretch.
    Returns whether it is gone.

    One that the system does not remove now is written down as a deletion of its own, which names
    it and asks no server. So no pass delivers it or asks the server about it again, and the upload
    loop removes it once it can, also where the pairing has ended by then (`go_on`)."""
    try:
        files.remove(pairing.ring_dir(dirs) / name)
    except OSError:
        _write_down(dirs, Deletion(secrets.token_hex(16), 0, 0, int(time.time()), shut=True,
                                   names=[name]))
        return False
    _forget_the_gone(dirs)
    return True


def remove_deleted_there(dirs: paths.Dirs, clients: Iterable[str], first: int,
                         last: int) -> set[str]:
    """Remove from the ring what the server on this computer has just deleted from `first` up to
    `last`, where one of the `clients` it was deleted for is this computer: the recordings that the
    server had as they are now. Returns the names of those that are still there, which the upload
    loop removes once it can (`remove_named`).

    No pass would ask the server about one that is delivered. It would go once a later one of its
    track is there, and none comes while recording is paused."""
    current = pairing.load(dirs)
    if current is None or current.client not in clients:
        return set()
    root = pairing.ring_dir(dirs)
    segments, there = ring.list_segments(root), run.delivered(root, run.uploaded_file(dirs))
    listed = covered(dirs)
    return {one.path.name for one in _in_a_ring(root, segments, first, last, closed=True)
            if one.path.name in there
            and (one.path.name in listed or not remove_named(dirs, one.path.name))}


def _forget_the_gone(dirs: paths.Dirs) -> None:
    """Have the two lists that name recordings of the ring name only those that it holds: what was
    delivered, and how much sound each side of a recording has. A name says when this computer
    recorded. The uploader drops the names from its list at its next pass. The other list is
    written only when somebody asks for the sizes, which may be never again."""
    from jobos.client.recorder import supervisor

    root = pairing.ring_dir(dirs)
    there = {segment.name for segment in ring.list_segments(root)}
    for path in (run.uploaded_file(dirs), root / supervisor.TRACKS_CACHE):
        named = files.read_json(path)
        if isinstance(named, dict) and not named.keys() <= there:
            files.write_json(path, {name: noted for name, noted in named.items()
                                    if name in there})


# -- the server ----------------------------------------------------------------------------

def ask(dirs: paths.Dirs, entry: Deletion, api: Api) -> Deletion:
    """Ask the server behind `api` to delete the stretch of `entry`, and note what it decides.
    Returns the entry with its request `DONE` or `CLOSED`. Where the server has deleted and could
    not remove everything yet, such as a file that is open there, it goes on with that by itself.
    The request is still `WAITING` then, with the answer noted, and each repetition is told how much
    is left.

    Raises `Unreachable`, also for an answer that is not that of a server which has deleted, or
    `Refused` for a refusal that is not for good. The request waits then and is repeated with the
    same identifier, by which a server that has done it already, and whose answer was lost, knows
    it. It is repeated for the same two moments: the entry has its end before the server hears of
    it.
    """
    entry = _with_its_end(dirs, entry)
    try:
        answer = api.delete(entry.id, entry.first, entry.last)
    except Refused as refused:
        if refused.status == 404:
            return _close(dirs, entry, NOT_SERVED)
        if (refused.error not in FOR_GOOD
                or refused.error == "bad_stretch" and not _is_over_there(dirs, api, entry.last)):
            raise
        return _close(dirs, entry, refused.error, words_of(refused))
    if not _has_deleted(answer):
        raise Unreachable(f"{api.server} did not answer as a JobOS server")
    return note(dirs, entry, request=WAITING if answer["unfinished"] else DONE, answer=answer)


@dataclass(frozen=True)
class Beforehand:
    """What a server says of a stretch before it is asked to delete it (`look`)."""

    answer: dict | None = None
    """What it would delete, counted as in the answer to a deletion, and what it would leave. None
    where it would delete nothing or has not said it."""
    refusal: str = ""
    """Why it would delete nothing (`_refusal`), empty where it would."""
    silent: Unreachable | Refused | None = None
    """Why it has not said what it would delete."""


def look(dirs: paths.Dirs, known: pairing.Pairing, first: int, last: int) -> Beforehand:
    """Ask the server of the pairing `known` what it would delete from `first` up to `last`. It
    deletes nothing, and is not waited for longer than `LOOK_SECONDS`, because a person waits."""
    api = Api.of(dirs, known, timeout=LOOK_SECONDS)
    try:
        answer = api.would_delete(first, last)
    except Refused as refused:
        if refused.status == 404:
            return Beforehand(refusal=_refusal(NOT_SERVED, None))
        # A stretch that has not ended by the server's clock has once the deletion is asked for.
        if refused.error in FOR_GOOD and refused.error != "bad_stretch":
            return Beforehand(refusal=_refusal(refused.error, words_of(refused)))
        return Beforehand(silent=refused)
    except Unreachable as error:
        return Beforehand(silent=error)
    finally:
        api.close()
    if not _has_deleted({**answer, "number": 0}):       # it has none before
        return Beforehand(silent=Unreachable(f"{api.server} did not answer as a JobOS server"))
    return Beforehand(answer)


def words_of(error: Exception) -> str:
    """The words of an answer that is none, for the middle of a sentence."""
    return " ".join(str(error).split()).rstrip(".")


def _has_deleted(answer: dict) -> bool:
    """Whether `answer` is that of a server which has carried out a deletion: its number, how much
    of each kind went and how much is left, and the two ends of what was removed, or null. Whatever
    else answers at the server's address, as a proxy before it can, does not say that."""
    span = answer.get("removed", False)
    if span is not None and not isinstance(span, dict):
        return False
    numbers = [answer.get(name) for name in ("number", "recordings", "bytes", "meetings", "notes",
                                             "unfinished")]
    if span is not None:
        numbers += [span.get("from"), span.get("to")]
    return all(type(one) is int and one >= 0 for one in numbers)


def _close(dirs: paths.Dirs, entry: Deletion, reason: str, words: str | None = None) -> Deletion:
    """Note that the server does not carry out the request of `entry`, and why. Where it has deleted
    and had only something left to remove, the end of the pairing ends the asking alone: the server
    goes on with that by itself, and the request is `DONE`."""
    if entry.answer is not None and reason in (UNPAIRED, *run.ENDED):
        return note(dirs, entry, request=DONE)
    return note(dirs, entry, request=CLOSED, reason=reason, words=words, closed=int(time.time()))


def _is_over_there(dirs: paths.Dirs, api: Api, last: int) -> bool:
    """Whether the moment `last` has passed by the server's clock, False also where that clock
    cannot be read. A server takes no stretch that ends in the future, and its clock can be some
    seconds behind this computer's. Such a refusal is over once the server's clock has passed the
    moment."""
    try:
        return float(api.status(run.report(dirs))["time"]) >= last
    except (Refused, KeyError, TypeError, ValueError):
        return False


def remove_what_came_back(dirs: paths.Dirs) -> list[Held]:
    """Remove what has turned up again of each deletion that was finished on this computer, as from
    a disk that was away, and return what went. For whoever ends the pairing: such a deletion leaves
    the list once the server has done its part, and nobody would know its recordings any more. One
    that the system does not remove now keeps its deletion on the list. So does a ring that is not
    found, because something of the deletion can be in it.

    Raises the `OSError` of a list that cannot be written only where that would lose something. Of
    a deletion of which all is gone the list has the truth already."""
    gone, unknown = [], pairing.ring_unknown(dirs) is not None
    for entry in entries(dirs):
        there = [] if entry.here else held_for(dirs, entry, entry.shut)
        if not there and (entry.here or not unknown or entry.request != WAITING):
            continue
        try:
            clear(dirs, entry, closed=False)
        except OSError:
            if unknown or held_for(dirs, entry, entry.shut):
                raise
        gone += [one for one in there if not one.path.exists()]
    return gone


def ask_before_leaving(dirs: paths.Dirs, current: pairing.Pairing | None) -> list[Deletion]:
    """Send every request that waits once more, while this computer still has the token of
    `current`, the pairing that is about to end. Returns those that are not done by then, and those
    that were made for another pairing: `give_up` then closes what still waits of them."""
    left, away = [], False
    api = None if current is None else Api.of(dirs, current)
    try:
        for entry in waiting(dirs):
            if not away and entry.of(current):
                try:
                    entry = ask(dirs, entry, api)
                except Unreachable:
                    away = True     # it is not asked for the others
                except Refused:
                    pass
            if entry.request != DONE:
                left.append(entry)
    finally:
        if api is not None:
            api.close()
    return left


def give_up(dirs: paths.Dirs, left: list[Deletion]) -> list[Deletion]:
    """Close the requests of `left` that wait, because the pairing has ended here, and return those
    that the server has not carried out. What is still to be removed from this computer stays to be
    removed, and no later pairing delivers it."""
    closed = [_close(dirs, entry, UNPAIRED) if entry.request == WAITING else entry
              for entry in left]
    return [entry for entry in closed if entry.request != DONE]


# -- the upload loop -----------------------------------------------------------------------

def go_on(dirs: paths.Dirs, current: pairing.Pairing | None, api: Api | None,
          closed: bool) -> None:
    """Go on with each deletion that is not finished: remove again what is still here, and send
    each request that waits, once. Of a finished one that is still kept, remove what has turned up
    since. Then end the pause that a command has left behind. For the start of a pass of the upload
    loop, which then delivers whatever no deletion covers.

    `current` is the pairing in force and `api` its server, both None on a computer that is not
    paired. `closed` is what `clear` takes. A request that the server does not take now, or of which
    it has something left to remove, raises nothing and is not logged, because the next pass repeats
    it. That one waits is for `jobos client status` to say.
    """
    away, kept = False, entries(dirs)
    looked = places(dirs) if kept else []
    for entry in kept:
        if _at_work(entry):
            continue
        if (entry.here or held_for(dirs, entry, closed or entry.shut, looked)
                or windows(dirs, entry)):
            entry = clear(dirs, _with_its_end(dirs, entry), closed).entry
        if entry.request != WAITING:
            continue
        if not entry.of(current):
            _close(dirs, entry, UNPAIRED)
        elif not away:
            try:
                entry = ask(dirs, entry, api)
            except Unreachable:
                away = True     # it is not asked for the others in this pass
            except Refused:
                pass
            if entry.request != WAITING:
                run.log.info("the server has carried out a deletion that had waited"
                             if entry.request == DONE else
                             f"the server refuses a deletion for good ({entry.reason})")
    _end_a_pause_left_behind(dirs, closed)


def _with_its_end(dirs: paths.Dirs, entry: Deletion) -> Deletion:
    """`entry` with the end of its stretch. One that has none yet reached to the present, and its
    command was ended before it had seen where. It ends when it was asked for: whether recording was
    paused since then or not, what was recorded afterward was not asked to be deleted."""
    return entry if entry.last is not None else note(dirs, entry, last=entry.asked)


def _at_work(entry: Deletion) -> bool:
    """Whether the command that asked for it may still be at work with it. For one that names its
    files there was none."""
    return entry.names is None and 0 <= time.time() - entry.asked < AT_WORK_SECONDS


def _end_a_pause_left_behind(dirs: paths.Dirs, closed: bool) -> None:
    """End the pause that a deletion has made, where nothing waits for it any more: its command is
    gone, and the recorder has closed its files, or every recording of the stretch before, or none
    is left. The pause of a deletion that is not in the list ends as well: that one is done, or its
    entry was lost. The flag is read before the list, because a command writes its entry down before
    it pauses.

    It ends too where the recorder could not end an encoder (`run.still_open_in_a_pause`): nothing
    would be recorded for as long as that one runs. The entry stays, and what it covers is removed
    once the recorder has begun the next files. And it ends where the recorder records into another
    directory than its settings name now: nobody sees it close its files there."""
    whose = pairing.whose_pause(dirs)
    if not pauses(whose):
        return
    entry = next((one for one in entries(dirs) if one.id == whose), None)
    if entry is None or not _at_work(entry) and (
            closed or entry.shut or not entry.here or run.still_open_in_a_pause(dirs)
            or pairing.earlier_ring(dirs) is not None):
        pairing.end_pause_of(dirs, whose)
