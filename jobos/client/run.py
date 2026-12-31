"""The uploader as a running thing: pass after pass, reports in between, patience on failure."""

from __future__ import annotations

import contextlib
import errno
import logging
import math
import os
import re
import secrets
import threading
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path
from typing import Callable, Iterator

import jobos
from jobos import files, paths, programs, ring, zone
from jobos.client import front_log, leave_out, pairing
from jobos.client.api import (FRONT_BYTES, FRONT_STRETCHES, Api, Elsewhere, Refused, Stranger,
                              Unreachable, encoded, system_name)
from jobos.client.uploader import Pass, Uploader, cannot_read, delivered, open_files

INTERVAL = 15.0
"""Seconds between passes over the ring when there is nothing left to send."""

REPORT_EVERY = 60.0
"""Seconds between status reports to the server."""

PASS_BUDGET = 60.0
"""Seconds one pass may spend sending before the loop looks at its other duties."""

TRY_BUDGET = 1.0
"""Seconds that the first pass after a failure may spend sending. Only at the end of a pass is it
known what the server took, and until then `jobos client status` says that it takes nothing. So
the first pass is a short one, and the next follows at once with the rest."""

LAST_PASS_BUDGET = 20.0
"""Seconds the pass after the recorder's end may spend sending. What it leaves goes with the
next start."""

WINDOWS_AGAIN = 3600.0
"""Seconds until the log of the windows is offered again to a server that does not take it."""

LOOK = 1.0
"""Seconds between two looks for a request (`ask_for_a_pass`) while the loop waits."""

_WAITS = (15.0, 30.0, 60.0, 120.0, 300.0)
"""How long to wait after the first, second, ... failure in a row, where the server refused or a
file of this computer could not be read or written. The last holds for every failure after it."""

_AWAY = (15.0, 30.0, 60.0)
"""The same where the server did not answer. A look at a server that is away costs a connection,
and one that is back is known to be there within a minute."""

ENDED = {"revoked": "the server ended this computer's pairing",
         "left": "this computer's pairing has ended on the server"}
"""The server's words for refusing a pairing that has ended, by its owner's doing or by the
computer's own leaving, and how each is told to the person."""

log = logging.getLogger("jobos.client")


def uploaded_file(dirs: paths.Dirs):
    return dirs.state / "uploaded.json"


def unanswered_file(dirs: paths.Dirs) -> Path:
    """The note about a server that does not answer or refuses. There is one note for both,
    because one of them holds at a time."""
    return dirs.state / "unanswered.json"


@dataclass(frozen=True)
class Standstill:
    """What the note about a server that takes nothing says, and how a person is told."""

    since: int
    """When the first of the passes in a row was not answered or, with a `refusal`, refused, in
    seconds since 1970 on this computer's clock."""
    again: int | None = None
    """When the recorder makes its next pass. None where the note does not tell: an older JobOS
    wrote it, or a pass that no other follows by itself."""
    refusal: str | None = None
    """The server's own words for why it refuses, None for a server that does not answer."""
    stranger: bool | None = None
    """Whether another program answers in the place of a server that does not (`api.Stranger`).
    None where nothing answers."""

    def why(self, server: str) -> str:
        """The sentence that says why nothing is delivered to `server`, and since when."""
        since = _moment(self.since)
        if self.refusal is None and self.stranger:
            return (f"Another program answers in the place of the server at {server} and is sent "
                    f"nothing. The server has not answered since {since}.")
        if self.refusal is None:
            return f"The server at {server} has not answered since {since}."
        return (f"The server at {server} has refused the recordings since {since} and says: "
                f"{self.refusal}.")

    def waits(self, runs: bool, now: float) -> str:
        """The sentence after it: until when what is recorded waits, and when the recorder
        tries again. `runs` is whether a recorder runs, without which nobody tries.

        A moment that has come by `now` is not named. The pass of that moment is on its way,
        or the computer has slept through the moment and some of the wait is left. The next
        try is no more than the longest wait away in either case.
        """
        silent = self.refusal is None
        if silent and self.again is None:
            return "What is recorded waits in the ring until it does."
        if not runs:
            return ("What is recorded waits in the ring until the recorder runs and the server "
                    f"{'answers' if silent else 'takes them'}.")
        until = "does" if silent else "takes them"
        if self.again is not None and self.again > now:
            when = f"at {_moment(self.again)}"
        else:
            when = "within a minute" if silent else "within five minutes"
        return (f"What is recorded waits in the ring until it {until}, and the recorder tries "
                f"again {when}.")


def _moment(seconds: float) -> str:
    """A moment as a person reads it, by this computer's clock."""
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(seconds))


def standstill(dirs: paths.Dirs, current: pairing.Pairing) -> Standstill | None:
    """What is noted of the server of the pairing `current`. None when it took the last
    recording or report, when the note is that of another pairing, and when the note cannot
    be read."""
    try:
        note = files.read_json(unanswered_file(dirs))
    except OSError:
        return None
    if not isinstance(note, dict):
        return None
    if (note.get("server"), note.get("client")) != (current.server, current.client):
        return None
    since, again, refusal = note.get("since"), note.get("again"), note.get("refusal")
    if type(since) is not int or not isinstance(refusal, str | None):
        return None
    return Standstill(since, again if type(again) is int else None, refusal,
                      note.get("stranger") is True or None)


def _keep(dirs: paths.Dirs, current: pairing.Pairing, still: Standstill) -> None:
    """Write the note. One that cannot be written is done without: what the caller has to tell
    is that a pass has failed."""
    known = {name: value for name, value in asdict(still).items() if value is not None}
    try:
        files.write_json(unanswered_file(dirs), {"server": current.server,
                                                 "client": current.client, **known})
    except OSError:
        pass


def unanswered(dirs: paths.Dirs, current: pairing.Pairing,
               away: Unreachable | None = None) -> None:
    """Note that the server of the pairing `current` did not answer a pass over the ring
    just now, which ended with `away`, for `jobos client status` to say. A note that says so
    already is left as it is: it tells when the first of the passes in a row was not answered, and
    when the recorder tries next. Only whether another program answers there is as it was the last
    time. The note of a refusal is written over."""
    still, stranger = standstill(dirs, current), isinstance(away, Stranger) or None
    if still is None or still.refusal is not None:
        still = Standstill(int(time.time()))
    elif still.stranger == stranger:
        return
    _keep(dirs, current, replace(still, stranger=stranger))


def note_refusal(dirs: paths.Dirs, current: pairing.Pairing, refused: Refused) -> None:
    """Note that the server of the pairing `current` refused a pass over the ring just now,
    and its words for why. Refusals in a row count from the first of them, and the words are
    those of the last. A refusal that ends the pairing is not noted (`ENDED`)."""
    if refused.error in ENDED:
        return
    still = standstill(dirs, current)
    if still is None or still.refusal is None:
        still = Standstill(int(time.time()))
    # For the middle of a sentence. An answer in JSON can come from another program in front
    # of the server as well, in more lines than one.
    words = " ".join(str(refused).split()).rstrip(".")
    _keep(dirs, current, replace(still, refusal=words))


def note_next_try(dirs: paths.Dirs, current: pairing.Pairing, at: float) -> None:
    """Add to the note about the server of `current`, where there is one, that the recorder
    makes its next pass at the moment `at`."""
    still = standstill(dirs, current)
    if still is not None:
        _keep(dirs, current, replace(still, again=int(at)))


def answered(dirs: paths.Dirs) -> None:
    """Remove the note of a server that did not answer or refused: it has taken a recording
    or this computer's report. A note that cannot be removed now goes with the next one."""
    try:
        files.remove(unanswered_file(dirs))
    except OSError:
        pass


def unanswered_since(dirs: paths.Dirs, current: pairing.Pairing) -> int | None:
    """Since when the server of the pairing `current` has not answered, in seconds since
    1970 on this computer's clock. None where that is not what is noted of it
    (`standstill`)."""
    still = standstill(dirs, current)
    return still.since if still is not None and still.refusal is None else None


def windows_dir(dirs: paths.Dirs) -> Path:
    """The directory with the log of the windows, among the files of whoever judges the pictures."""
    return leave_out.kept_in(dirs) / "front"


def untaken_file(dirs: paths.Dirs) -> Path:
    """The note about a server that does not take the log of the windows (`send_windows`)."""
    return dirs.state / "untaken.json"


def windows_wait(dirs: paths.Dirs, current: pairing.Pairing) -> str | None:
    """What a person is told while the server of the pairing `current` does not take the log of the
    windows. None where nothing of that kind is noted of it."""
    try:
        note = files.read_json(untaken_file(dirs))
    except OSError:
        return None
    if not isinstance(note, dict) or note.get("client") != current.client:
        return None
    return ("The server is older than this JobOS and does not take the log of the windows yet."
            if note.get("older") else
            "The log of the windows does not reach the server: what stands in front of it does "
            "not pass on `/v1/front`.") + f" It is kept here for {front_log.KEPT_DAYS} days."


def request_file(dirs: paths.Dirs) -> Path:
    return dirs.state / "deliver-now.request"


def ask_for_a_pass(dirs: paths.Dirs) -> None:
    """Have the upload loop that runs on this computer make its next pass now, and not at the
    end of its wait, and tell the server in it how this computer stands. A loop that is in the
    middle of a pass makes another right after it.

    The request is a file, because Windows has no signal that one program can send another.
    The loop looks for it while it waits, and removes it. The file holds a word made for this
    request, by which the loop knows one that it has taken and could not remove. A request
    that cannot be written is done without: the loop then waits as long as it would have.
    """
    try:
        files.write_json(request_file(dirs), {"id": secrets.token_hex(8)}, lasting=False)
    except OSError:
        pass


def kept_dir(dirs: paths.Dirs) -> Path:
    """The directory whose lock says that the ring is kept as it is (`ring_kept`)."""
    return dirs.state / "ring-kept"


@contextlib.contextmanager
def ring_kept(dirs: paths.Dirs) -> Iterator[None]:
    """Have nothing taken out of the ring of this home while the block runs: no recorder begins a
    pass, not the last one at its end either, and one that had begun takes nothing out. For
    `jobos uninstall`, where the person keeps the recordings. A pass removes what the server has,
    and sets aside what an earlier pairing has left.

    This is a lock, as a recorder takes one on its ring, and no flag. The system gives it up when
    the process ends, however it ends, so none is left behind that would keep a later recorder
    from delivering. Its file goes with the block, or with the working files after a process that
    was killed. Raises `OSError` where the lock cannot be made, and leaves nothing of it then, and
    that of `errno.EBUSY` where another program holds it.
    """
    from jobos.client.recorder import AlreadyRunning, supervisor

    directory = kept_dir(dirs)
    missing = [path for path in (directory, *directory.parents) if not path.exists()]

    def put_away() -> None:
        with contextlib.suppress(OSError):
            files.remove(directory / supervisor.LOCK)
            for path in missing:
                path.rmdir()

    try:
        files.private_dir(directory)
        held = supervisor.claim(str(directory))
    except AlreadyRunning:
        raise OSError(errno.EBUSY, "another program holds it", str(directory)) from None
    except OSError:
        put_away()
        raise
    try:
        with held:
            yield
    finally:
        put_away()


def ring_is_kept(dirs: paths.Dirs) -> bool:
    """Whether a program has the ring kept as it is now."""
    from jobos.client.recorder import supervisor

    return supervisor.claimed(kept_dir(dirs)) is True


def report(dirs: paths.Dirs, last: Pass | None = None) -> dict:
    """What this computer tells its server about itself. Of the ring that is what was recorded for
    the pairing in force (`_ours`)."""
    since = _ours(dirs)
    segments = [segment for segment in ring.list_segments(pairing.ring_dir(dirs))
                if segment.start >= since]
    recorder = files.read_json(pairing.recorder_dir(dirs) / "status.json")
    if isinstance(recorder, dict):
        recorder.pop("call", None)      # it can be older than this pairing, or than the recorder
    return {
        "client": {"version": jobos.__version__, "system": system_name()},
        "paused": pairing.is_paused(dirs),
        "ring": {
            "segments": len(segments),
            "bytes": sum(segment.size for segment in segments),
            "oldest": segments[0].start if segments else None,
            "newest": segments[-1].start if segments else None,
        },
        "waiting": last.waiting if last is not None else None,
        "call": last_call(dirs),
        "recorder": recorder,
    }


def last_call(dirs: paths.Dirs) -> dict | None:
    """What the recorder knows of the last call at this computer, as its status has it
    (`calls.Calls.report`): `since` when, and when it `ended`. None where it knows of none, where
    the call was under an earlier pairing, and where one went on for a recorder that no longer
    runs."""
    from jobos.client import describe       # which uses this module itself
    from jobos.client.recorder import supervisor

    where = pairing.recorder_dir(dirs)
    try:
        status = files.read_json(where / "status.json")
    except OSError:
        return None
    call = status.get("call") if isinstance(status, dict) else None
    if not isinstance(call, dict) or not call.get("since") or call["since"] < _ours(dirs):
        return None
    if (call.get("ended") is None
            and not describe.runs(status, time.time(), supervisor.claimed(where))):
        return None
    return call


def _ours(dirs: paths.Dirs) -> int:
    """From which second on a recording in the ring counts as one for the pairing in force
    (`pairing.recorded_since`). Every one does where this computer is not paired, and where nobody
    can tell it: nothing is sent then, and nothing can be said to be of another pairing."""
    try:
        current = pairing.load(dirs)
        return 0 if current is None else pairing.recorded_since(dirs, current)
    except OSError:
        return 0


def unsent(dirs: paths.Dirs) -> list[ring.Segment]:
    """The segments in the ring that hold a recording, that no server has confirmed and that no
    deletion is about to remove. While this computer is paired they are those that wait to be sent:
    none of them is of an earlier pairing (`of_an_earlier_pairing`)."""
    since = _ours(dirs)
    return [segment for segment in _undelivered(dirs) if segment.start >= since]


NAMED = 4
"""How many recordings that cannot be read are looked for (`unread`): the picture and the sound of
two periods."""


def unread(dirs: paths.Dirs) -> list[OSError]:
    """Why the oldest of the `unsent` cannot be read at this moment, an error for each, up to the
    first one that can. The others are sent without them, so those that stay unreadable are the
    oldest before long. There are `NAMED` at the most, because a disk that fails can take long over
    each."""
    found = []
    for segment in unsent(dirs)[:NAMED]:
        refused = cannot_read(pairing.ring_dir(dirs) / segment.name)
        if refused is None:
            break
        found.append(refused)
    return found


def of_an_earlier_pairing(dirs: paths.Dirs) -> list[ring.Segment]:
    """Those in the ring that would be `unsent` but for having been recorded before the pairing in
    force was made. No pass sends them, and the next one sets them aside."""
    since = _ours(dirs)
    return [segment for segment in _undelivered(dirs) if segment.start < since]


def _undelivered(dirs: paths.Dirs) -> list[ring.Segment]:
    from jobos.client import deletions      # which uses this module itself

    root = pairing.ring_dir(dirs)
    have = delivered(root, uploaded_file(dirs)) | deletions.covered(dirs)
    return [segment for segment in ring.list_segments(root)
            if segment.name not in have and not ring.holds_nothing(root / segment.name)]


def drop_delivered(dirs: paths.Dirs) -> None:
    """Delete from the ring what a server has confirmed. For a pairing that has ended: the
    uploader keeps the newest segment of each track in the ring, delivered or not."""
    root = pairing.ring_dir(dirs)
    for name in delivered(root, uploaded_file(dirs)):
        _delete(root / name)


def _delete(path: Path) -> None:
    """Delete a file that nothing will send: a confirmed one is never sent again, and an empty
    one never at all. So one that cannot be deleted now, being open on Windows, may stay."""
    try:
        files.remove(path)
    except OSError:
        pass


KEEP_FREE = 2 * 1024 ** 3
"""Bytes that stay free on the disk of what is set aside, as many as a recorder keeps free for its
ring. A recording from another volume is copied there, and nothing makes room there again."""


def set_aside_dir(dirs: paths.Dirs) -> Path:
    return dirs.data / "set-aside"


def _aside_for(dirs: paths.Dirs, job: str | None, now: float, sent: bool = False) -> Path:
    """The directory for what is set aside at the moment `now` and was recorded for `job`. What a
    server has, as `sent` says, gets one of its own (`is_sent`)."""
    known = re.fullmatch("[a-z0-9-]+", job or "") is not None
    stamp = time.strftime("%Y%m%dT%H%M%S", time.gmtime(now))
    return set_aside_dir(dirs) / f"{stamp}{_SENT if sent else ''}-{job if known else 'unknown'}"


_SENT = ".sent"


def is_sent(directory: Path) -> bool:
    """Whether a directory of what was set aside holds recordings that a server has."""
    return directory.name.partition("-")[0].endswith(_SENT)


def _move_aside(recording: Path, where: Path) -> None:
    """Move a recording into the directory `where`, which is made for it. A ring can be on another
    volume than the person's home."""
    files.private_dir(where)
    try:
        files.move(recording, where / recording.name, keep_free=KEEP_FREE)
    except OSError:
        try:
            where.rmdir()       # which the system does where it is empty
        except OSError:
            pass
        raise


def set_aside(dirs: paths.Dirs, new: pairing.Pairing) -> tuple[list[ring.Segment], Path | None]:
    """Take an earlier pairing's recordings out of the ring before `new` becomes the pairing.

    The ring is delivered to whatever server this computer is paired with. What is in it when
    a pairing is made was recorded for the pairing before, and may go with the new one only
    if that was for the same server and the same job. Otherwise what a server already has is
    deleted, and the recordings no server has are moved to a directory of their own beside the
    ring, where nothing sends them. A ring whose pairing is not known is treated as another's.

    Of a ring that the person kept when JobOS was taken off (`pairing.keep`), all are moved for
    whichever pairing, and none is deleted. What a server has gets a directory of its own.

    What a deletion is still to remove stays in the ring for a later pass, which removes it, and
    none sends it (`deletions.covered`).

    Returns the segments moved and where they are now, or `([], None)`. Raises `OSError` when a
    file cannot be moved; nothing may be sent for `new` then.
    """
    from jobos.client import deletions      # which uses this module itself

    root, kept = pairing.ring_dir(dirs), pairing.is_kept(dirs)
    before = pairing.recorded_for(dirs)
    if not kept and (before == pairing.records_for(new) or not ring.list_segments(root)):
        return [], None
    have = delivered(root, uploaded_file(dirs))
    try:
        deleted = deletions.still_to_remove(dirs)
    except deletions.Unreadable:
        deleted = set()     # all are moved then, and nothing there is sent
    job, now = (before or {}).get("job"), time.time()
    moved, places = [], set()
    for segment in ring.list_segments(root):
        sent = segment.name in have
        if sent and not kept or ring.holds_nothing(root / segment.name):
            _delete(root / segment.name)
            continue
        if segment.name in deleted:
            continue
        where = _aside_for(dirs, job, now, sent)
        _move_aside(root / segment.name, where)
        moved.append(segment)
        places.add(where)
    if kept:
        # A pass removes from the ring what this note names, and the ring can have more on a disk
        # that is not attached now. Without the note a pass sets all of that aside.
        files.remove(uploaded_file(dirs))
    return moved, None if not places else places.pop() if len(places) == 1 else set_aside_dir(dirs)


def _sets_aside(dirs: paths.Dirs) -> Callable[[ring.Segment], bool]:
    """What a pass does with a segment that was recorded before the pairing in force was made, as
    `set_aside` does when a pairing is made: the recordings of one pass and one job get a directory
    of their own. The job is the one that this computer recorded for at that time, as far as it is
    known (`pairing.recorded_before`)."""
    root, now = pairing.ring_dir(dirs), time.time()

    def aside(segment: ring.Segment) -> bool:
        if ring.holds_nothing(root / segment.name):
            _delete(root / segment.name)
            return False
        job = pairing.recorded_before(dirs, segment.start)
        _move_aside(root / segment.name, _aside_for(dirs, job, now))
        return True

    return aside


def sent(done: Pass) -> str:
    """The log's line for a pass that delivered something."""
    count = len(done.sent)
    return (f"sent {count} segment{'' if count == 1 else 's'}, {done.sent_bytes} bytes; "
            f"{done.waiting} waiting")


def moved_aside(dirs: paths.Dirs, done: Pass) -> str:
    """The log's line for a pass that set aside what an earlier pairing had left."""
    count = len(done.aside)
    return (f"moved {count} segment{' that was' if count == 1 else 's that were'} recorded before "
            f"this pairing to {set_aside_dir(dirs)}; nothing there is sent")


def closed_for_a_pause(dirs: paths.Dirs) -> bool:
    """Whether recording is paused and the recorder has closed its files for the pause: its
    writers are stopped (`_stopped_for_a_pause`), and it names no file that an encoder still has.
    From then on the newest file of each track is finished, and a pass over the ring need not
    wait until it has been still for `ring.QUIET` seconds.

    The recorder of an earlier JobOS, which can still run beside a newer uploader, names no open
    file in its status. It is believed as soon as its writers are stopped.
    """
    return any(not open_files(status) for status in _stopped_for_a_pause(dirs))


def still_open_in_a_pause(dirs: paths.Dirs) -> bool:
    """Whether recording is paused, the recorder has stopped its writers, and an encoder that it
    could not end within seconds still has its file. The system can hold a program in that state for
    any length of time, and a longer pause does not make it end."""
    return any(open_files(status) for status in _stopped_for_a_pause(dirs))


def _stopped_for_a_pause(dirs: paths.Dirs) -> Iterator[dict]:
    """The statuses in which a recorder says that its writers are stopped for the pause that is in
    force.

    While the flag of a pause exists, no writer is started. A recorder stops the writers
    that ran within one of its passes, and then says of both tracks in its status that
    they have no signal. A status that says anything else of a track is none of these.

    Nor is a status that was not written after the pause began. A recorder that said that
    its writers are stopped, as it does while the screen is locked, may have started them
    since, and says so only at the end of its pass.

    A recorder that waits for its ring has its status in the default one, and so has a recorder of
    an earlier JobOS whose settings name a ring of another place and no file for the status. So
    that one is looked at as well.
    """
    flag = pairing.paused_flag(dirs)
    for place in (pairing.ring_dir(dirs), dirs.data / "ring"):
        said = place / "status.json"
        try:
            if said.stat().st_mtime_ns <= flag.stat().st_mtime_ns:
                continue
        except OSError:
            continue
        status = files.read_json(said)
        if isinstance(status, dict) and all(
                (status.get(track) or {}).get("state") in ("no_signal", "stopped")
                for track in ("video", "audio")):
            yield status


def uploader_for(dirs: paths.Dirs, api: Api) -> Uploader:
    """What delivers this computer's ring to the server behind `api`: every pass is one of its.
    None sends what a deletion covers or what was recorded under an earlier pairing, and none takes
    anything out of a ring that is kept as it is (`ring_kept`). With each recording goes what is
    known of the last call (`last_call`)."""
    from jobos.client import deletions      # which uses this module itself

    api.last_call = lambda: last_call(dirs)
    return Uploader(api, pairing.ring_dir(dirs), uploaded_file(dirs), ffprobe=_ffprobe,
                    since=lambda: _since(dirs, api),
                    aside=_sets_aside(dirs),
                    covered=lambda: deletions.covered(dirs),
                    deleting=lambda name, ended: deletions.holds(dirs, name, ended),
                    delete=lambda name: deletions.remove_named(dirs, name),
                    kept=lambda: ring_is_kept(dirs))


def _since(dirs: paths.Dirs, api: Api) -> int:
    """From which second on the recordings are those of the pairing that `api` sends for
    (`pairing.recorded_since`). Between the moment at which its caller read the pairing and this
    one the person can have left the job and paired the computer for another. What is recorded since
    then is not for the server behind `api`, so an `Undated` ends the pass. The loop does not take
    that for a failed one (`_Loop.step`)."""
    current = pairing.load(dirs)
    if current is None or current.token != api.token:
        raise pairing.Undated(errno.EINVAL, "the pairing has ended or is another one since this "
                                            "pass over the ring began",
                              str(pairing.settings_file(dirs)))
    return pairing.recorded_since(dirs, current)


def go_on_with_deletions(dirs: paths.Dirs, current: pairing.Pairing | None, api: Api | None,
                         closed: bool) -> None:
    """What a pass begins with (`deletions.go_on`). A file of this computer that cannot be written
    keeps a deletion unfinished and no recording from being delivered that it does not cover."""
    from jobos.client import deletions      # which uses this module itself

    try:
        deletions.go_on(dirs, current, api, closed)
    except OSError as error:
        log.warning("a deletion could not go on: %s", error)


def _ffprobe() -> str:
    """The `ffprobe` that stands beside the ffmpeg of the recorder's settings.

    The recorder does not start with a settings file that it refuses, or with a setting that
    names no program. What it recorded before is delivered all the same: the ffmpeg that is
    taken without a setting is meant then, or the `ffprobe` that is found by its own name.
    """
    from jobos.client.recorder import supervisor

    try:
        settings = supervisor.load_config(supervisor.settings_path())
    except (OSError, ValueError):
        settings = supervisor.defaults()
    return programs.ffprobe_for(str(settings["ffmpeg"]))


def deliver_the_rest(dirs: paths.Dirs, budget_seconds: float = LAST_PASS_BUDGET,
                     done: Pass | None = None) -> Pass | None:
    """One pass for a recorder that has ended, which also sends the files it wrote last.

    While a recorder runs, the newest file of each track is open, and a pass leaves it alone
    until it has been still for a while. A recorder that has ended has closed its files, so
    there is nothing to wait for. The server is then told how this computer stands: the loop
    reports once a minute, and its last report said that the recorder ran. None when this
    computer is not paired, or while the ring is kept as it is (`ring_kept`). Raises what a pass
    raises; what was not delivered stays in the ring then. `done` is as in `Uploader.run_once`.
    """
    current = pairing.load(dirs)
    if current is None or ring_is_kept(dirs):
        return None
    api = Api.of(dirs, current)
    try:
        uploader = uploader_for(dirs, api)
        try:
            last = uploader.run_once(budget_seconds=budget_seconds, quiet=0.0, done=done)
        except Unreachable as away:
            unanswered(dirs, current, away)
            raise
        except Refused as refused:
            note_refusal(dirs, current, refused)
            raise
        if last.aside:
            log.info("%s", moved_aside(dirs, last))
        heard = bool(last.sent or last.deleted or last.undeleted)
        try:
            api.status(report(dirs, last))
            heard = True
        except (Unreachable, Refused) as error:
            # The recordings are delivered. Only the server's view of this computer is old.
            log.warning("the server was not told that the recorder has ended: %s", error)
        else:
            with contextlib.suppress(Unreachable, Refused, OSError):
                send_windows(dirs, current, api, quiet=0.0)     # or else at the next start
        if heard:
            answered(dirs)
        return last
    finally:
        api.close()


def send_windows(dirs: paths.Dirs, current: pairing.Pairing, api: Api,
                 quiet: float = front_log.QUIET_SECONDS, *, up_to_now: bool = False) -> bool:
    """Deliver the log of the windows (`front_log`) to the server behind `api`, which is that of
    `current`: every file that was last written at least `quiet` seconds ago, the oldest first.
    What the server has taken is deleted here, and so is what it cannot read. The same file could
    not be read another time either, and it must not hold up the later ones.

    With `up_to_now` the later files go after them, as they are at this moment. Those stay, because
    somebody can still be writing them, and go once more when nobody does. The server puts a file
    that comes a second time in the place of the first (`jobos.server.front.Front.take`).

    Returns False where the server does not take the log. One that is older than the log does not
    know the address, and a proxy in front of a newer one can keep the request from it. The files
    stay then, `jobos client status` says why (`windows_wait`), and nothing is raised: the
    recordings are taken all the same, and must not wait for this. Any other refusal is raised as
    that of a recording is.
    """
    while True:
        going, stretches = _next_windows(dirs, api, quiet)
        stay = up_to_now and not going
        if stay:
            going, stretches = _next_windows(dirs, api, 0.0, stay=True)
        if not going:
            return True
        try:
            damaged = api.front(stretches)
        except (Elsewhere, Refused) as error:
            older = isinstance(error, Refused)
            if older and error.status != 404:
                raise
            log.info("the log of the windows is not taken and stays here: %s", error)
            with contextlib.suppress(OSError):
                files.write_json(untaken_file(dirs), {"client": current.client, "older": older})
            return False
        with contextlib.suppress(OSError):
            files.remove(untaken_file(dirs))
        if stay:
            return True
        for place, path in enumerate(going):
            if place in damaged:
                log.warning("deleted %s of the log of the windows: the server cannot read it",
                            path.name)
            files.remove(path)


def _next_windows(dirs: paths.Dirs, api: Api, quiet: float, *,
                  stay: bool = False) -> tuple[list[Path], list[dict]]:
    """The files of the log that go with the next request, and what it says of each. One that says
    neither a window nor a time in which nobody touched the computer is deleted, and so is one that
    cannot be read, except with `stay`. One that a deletion is about to remove stays where it is."""
    from jobos.client import deletions      # which uses this module itself

    # The files are found before it is asked since when this pairing records. So none of them is of
    # a pairing that was made in between.
    found = [one for one in front_log.written(windows_dir(dirs))
             if abs(time.time() - one.last) >= quiet]
    since, deleted = _since(dirs, api), deletions.stretches(dirs) if found else []
    going, stretches, size = [], [], len(encoded({"stretches": []}))
    for one in found:
        if one.first < since or any(one.holds(*stretch) for stretch in deleted):
            continue
        try:
            stretch = front_log.entry(one)
        except FileNotFoundError:
            continue        # a deletion has just taken it
        except ValueError as error:
            if not stay:
                log.warning("deleted %s of the log of the windows: %s", one.path.name, error)
            stretch = {"rows": []}
        if not stretch["rows"] and not stretch.get("untouched"):
            if not stay:
                files.remove(one.path)
            continue
        size += len(encoded(stretch)) + len(", ")
        if len(going) == FRONT_STRETCHES or size > FRONT_BYTES:
            break
        going.append(one.path)
        stretches.append(stretch)
    return going, stretches


def drop_windows(dirs: paths.Dirs, current: pairing.Pairing | None) -> None:
    """Delete the files of the log of the windows that no server is to have any more: those that
    have waited for `front_log.KEPT_DAYS`, and those from before the pairing `current`, which are
    all of them where there is none. They are of another job, and nobody looks into this log where
    it lies, as they can into recordings that were set aside. A file that cannot be deleted now is
    not sent, and goes with the next pass."""
    found, since = front_log.written(windows_dir(dirs)), 0 if current else math.inf
    if current and found:
        with contextlib.suppress(OSError):      # nobody can tell it, and nothing is sent either
            since = pairing.recorded_since(dirs, current)
    oldest = time.time() - front_log.KEPT_DAYS * 24 * 3600
    for one in found:
        if one.last < oldest or one.first < since:
            with contextlib.suppress(OSError):
                files.remove(one.path)


def forget_ended(dirs: paths.Dirs, current: pairing.Pairing, refused: Refused) -> str | None:
    """Forget `current`, the pairing that a request was refused for, if the refusal says
    that the pairing has ended on the server. With the pairing goes the flag that the
    recorder watches, so recording stops too, and the switch of the reader. A refusal that
    says something else is noted for `jobos client status` (`note_refusal`).

    Returns how the pairing ended, as the beginning of a sentence, or None when nothing was
    forgotten: the refusal says something else, or `current` is no longer the pairing of
    this computer. What was refused is the pairing the request was made with. If the
    computer has left and been paired anew since the request was made, another pairing is
    on disk by now, and that one is not this refusal's to remove.
    """
    from jobos.client.reader.run import forget      # which uses this module itself

    how = ENDED.get(refused.error)
    if how is None:
        note_refusal(dirs, current, refused)
        return None
    if pairing.load(dirs) != current:
        return None
    pairing.clear(dirs)
    forget(dirs)
    return how


def upload_until(stop: threading.Event, dirs: paths.Dirs, interval: float = INTERVAL,
                 report_every: float = REPORT_EVERY) -> None:
    """Keep the ring delivered until `stop` is set.

    A computer that is not paired waits and looks again, so that pairing it needs no restart.
    When the server says the pairing was ended, by its owner or by this computer's own
    leaving, the computer forgets the server, which also stops the recorder. A pass that
    fails, because the server is away or a file of this computer cannot be read or written,
    is tried again later; nothing ends the loop but `stop`. A request for a pass ends any
    wait of the loop (`ask_for_a_pass`). Since when the server has not answered or has
    refused, with its words, and when it is tried next, is noted for `jobos client status`
    (`standstill`), until a pass goes through in which it takes a recording or a report.
    """
    loop = _Loop(dirs, interval, report_every)
    try:
        while not stop.is_set():
            zone.read_anew()
            try:
                wait = loop.step()
                loop.failures = 0
            except Unreachable as unreachable:
                wait = loop.failed(_AWAY)
                if loop.failures == 1:
                    log.warning("%s; segments stay in the ring until it does", unreachable)
            except Refused as refused:
                wait = loop.failed(_WAITS)
                log.warning("the server refused: %s; trying again in %d s", refused, wait)
            except OSError as error:
                # The disk is full, or another program holds a file this pass needs.
                wait = loop.failed(_WAITS)
                log.warning("a pass over the ring failed: %s; trying again in %d s", error, wait)
            loop.wait(stop, wait)
    finally:
        loop.close()


class _Loop:
    """What the loop carries from one pass to the next."""

    def __init__(self, dirs: paths.Dirs, interval: float, report_every: float):
        self.dirs, self.interval, self.report_every = dirs, interval, report_every
        self.api: Api | None = None
        self.known: pairing.Pairing | None = None
        self.failures = 0
        self.refused = False                # whether the server takes no recordings now
        self.reported = float("-inf")
        self.windows_at = float("-inf")     # from when on the log of the windows may be offered
        self.last: Pass | None = None
        self.taken: str | None = None       # the word of the request that was taken last
        self.asked = False                  # whether the next pass is the one that it asks for
        self.unmoved: str | None = None     # why the last pass could not set something aside

    def step(self) -> float:
        """One pass, or none while the ring is kept as it is (`ring_kept`). Returns the seconds to
        wait before the next.

        A pass that ends in an error has not failed where its pairing has ended by then, or is
        another one: the person has left the job while it was under way. The next step goes by the
        pairing that is in force, and comes at once.
        """
        dirs, self.refused = self.dirs, False
        asked, self.asked = self.asked, False
        if ring_is_kept(dirs):
            return self.interval
        current = pairing.load(dirs)
        if current != self.known:
            self.close()
            self.api = Api.of(dirs, current) if current else None
            self.known, self.last = current, None
            self.reported = self.windows_at = float("-inf")
        closed = closed_for_a_pause(dirs)
        go_on_with_deletions(dirs, current, self.api, closed)
        drop_windows(dirs, current)
        if self.api is None:
            return self.interval
        done = Pass()
        try:
            uploader = uploader_for(dirs, self.api)
            # What a paused recorder was recording is sent at once: `jobos client leave`
            # waits for it.
            quiet = 0.0 if closed else ring.QUIET
            budget = TRY_BUDGET if self.failures else PASS_BUDGET
            unread = self.last.unread if self.last else {}
            self.last = uploader.run_once(budget_seconds=budget, quiet=quiet, done=done,
                                          unread=unread)
            if self.last.sent:
                log.info("%s", sent(self.last))
            if self.last.aside:
                log.info("%s", moved_aside(dirs, self.last))
            unmoved = self.last.unmoved and paths.refused(self.last.unmoved)
            if unmoved and unmoved != self.unmoved:
                log.warning("a segment that was recorded before this pairing cannot be set aside: "
                            "%s; it stays where it is and is not sent", unmoved)
            self.unmoved = unmoved
            for name in self.last.unread.keys() - unread.keys():
                log.warning("%s; this recording waits, and the others are sent",
                            paths.refused(self.last.unread[name]))
            # A pass with nothing to send and no report to make has asked the server nothing.
            heard = bool(self.last.sent or self.last.deleted or self.last.undeleted)
            due = self.report()
            if due or heard:
                answered(dirs)
            # The recordings go first, because nobody can make them again. Once a pause has closed
            # the files the log goes at once, as they do. A pass that was asked for brings what is
            # in the log up to now: the recorder can have closed its film for a question about the
            # last minutes.
            if (due or closed) and time.monotonic() >= self.windows_at and not send_windows(
                    dirs, current, self.api, 0.0 if closed else front_log.QUIET_SECONDS,
                    up_to_now=asked):
                self.windows_at = time.monotonic() + WINDOWS_AGAIN
        except Unreachable as away:
            unanswered(dirs, current, away)
            raise
        except Refused as refused:
            how = forget_ended(dirs, current, refused)
            if refused.error not in ENDED:
                self.last, self.refused = done, True
                raise
            if how:
                # `left` is this computer's own doing: by a leave that is under way, or by one that
                # was cut off before it forgot the pairing.
                log.log(logging.INFO if refused.error == "left" else logging.WARNING,
                        "%s; recording stops", how)
            return 0.0
        except OSError:
            # An error of `forget_ended` does not come here. That one ends the pairing itself, and
            # the log has to say what it could not do.
            if pairing.load(dirs) == current:
                raise
            return 0.0
        # Those that cannot be read are tried once in an interval.
        return 0.0 if self.last.waiting > len(self.last.unread) else self.interval

    def report(self) -> bool:
        """Tell the server how this computer stands, unless it was told in the last minute
        (`report_every`). Returns whether it was told now."""
        if time.monotonic() - self.reported < self.report_every:
            return False
        answer = self.api.status(report(self.dirs, self.last))
        self.reported = time.monotonic()
        with contextlib.suppress(OSError):      # the answer to the next report has it again
            pairing.renamed(self.dirs, self.known, answer.get("job"))
        return True

    def report_meanwhile(self) -> None:
        """The same between two passes, while the server takes no recordings (`refused`). It can
        take this all the same, as one does whose disk has too little room, and nobody else tells
        its owner that this computer records, or why it does not.

        Where that is refused as well, or fails, the next pass sees to it. The pairing is looked at
        first: a person who has left the job meanwhile tells its server nothing any more."""
        try:
            self.refused = self.refused and pairing.load(self.dirs) == self.known
            if self.refused:
                self.report()
        except (Unreachable, Refused, OSError):
            self.refused = False

    def failed(self, waits: tuple[float, ...]) -> float:
        """Count a failed pass. Returns how long to wait after it, which is the one of `waits`
        that is in turn, and notes when that wait is over."""
        self.failures += 1
        wait = waits[min(self.failures, len(waits)) - 1]
        if self.known is not None:
            note_next_try(self.dirs, self.known, time.time() + wait)
        return wait

    def wait(self, stop: threading.Event, seconds: float) -> None:
        """Wait for `seconds`, or until `stop` is set or a pass is asked for
        (`ask_for_a_pass`). A request changes nothing in the count of failures: where the
        pass after it fails as well, the wait that is next in turn follows. The reports go on
        meanwhile where they can (`report_meanwhile`)."""
        until = time.monotonic() + seconds
        while not stop.is_set() and not self._asked():
            left = until - time.monotonic()
            if left <= 0:
                return
            self.report_meanwhile()
            stop.wait(min(left, LOOK))

    def _asked(self) -> bool:
        """Whether a pass is asked for. A request is taken once, also where its file cannot be
        removed. A file that cannot be read at the moment is looked at again."""
        path = request_file(self.dirs)
        try:
            request = files.read_json(path)
        except OSError:
            return False
        word = request.get("id") if isinstance(request, dict) else None
        if not isinstance(word, str) or word == self.taken:
            return False
        self.taken, self.asked = word, True
        self.reported = float("-inf")       # what has changed is for the server to know as well
        try:
            files.remove(path)
        except OSError:
            pass   # in use, on Windows; it is known by its word, and asks for nothing more
        return True

    def close(self) -> None:
        if self.api is not None:
            self.api.close()
            self.api = None
