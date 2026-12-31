"""What this computer knows about its server: the address, its own token and the job.

The pairing is one private file. Beside it stands a flag file that the recorder watches: while
the flag exists this computer is paired and may record. Removing the pairing removes the flag,
and the recorder stops within one of its passes. A second flag pauses the recording while it
exists (`paused_flag`). It can say when the pause ends, and the recorder then lets go of it.

A third file notes for which server and job this computer records, and since when. It outlives the
pairing, so that a later pairing can tell whether what is still in the ring is its own. A recording
that began before that moment was made under an earlier pairing, wherever it lies and whenever it is
found, and is never sent under this one (`recorded_since`).
"""

from __future__ import annotations

import contextlib
import errno
import math
import os
import re
import secrets
import time
from dataclasses import asdict, dataclass, replace
from pathlib import Path

from jobos import files, paths


@dataclass(frozen=True)
class Pairing:
    server: str
    client: str
    token: str
    job: dict


def settings_file(dirs: paths.Dirs) -> Path:
    return dirs.config / "client.json"


def paired_flag(dirs: paths.Dirs) -> Path:
    return dirs.state / "paired"


def paused_flag(dirs: paths.Dirs) -> Path:
    """The flag of a pause. That it exists is all that the recorder asks in a pass, once it has let
    go of one whose time is over (`let_go`). Everybody else asks `is_paused`, because no recorder
    need be there. Its text says whose pause it is (`whose_pause`)."""
    return dirs.state / "paused"


def is_paused(dirs: paths.Dirs) -> bool:
    """Whether recording is paused now. A flag that cannot be read at this moment is taken for a
    pause that goes on."""
    flag = paused_flag(dirs)
    try:
        return whose(flag) is not None
    except OSError:
        return flag.exists()


def whose_pause(dirs: paths.Dirs) -> str | None:
    """Whose pause is in force: the text that `pause_for` was given, for the person's own an empty
    one or one with its end (`persons`), None while recording is not paused. A pause whose time is
    over is none, also where its flag is still there."""
    return whose(paused_flag(dirs))


def whose(flag: Path) -> str | None:
    """`whose_pause` for the recorder, which has the flag from its settings."""
    return _in_force(_text(flag), time.time())


def _text(flag: Path) -> str | None:
    """What the flag says, None where there is none."""
    try:
        return files.read_text(flag, errors="replace")
    except FileNotFoundError:
        return None


_WITH_AN_END = re.compile("until ([0-9]+) since ([0-9]+)")
"""The text of a pause that ends by itself: when, and when it began, in seconds since 1970."""

CORRECTED_SECONDS = 60
"""By how much a clock can be set back to before the beginning of a pause, and the pause keeps its
end. It lasts longer by no more than that. Systems correct their clocks by a second now and then."""


def persons(whose: str | None) -> bool:
    """Whether a pause with this text (`whose_pause`) is the person's own, with its end or without
    one."""
    return whose == "" or ends_at(whose) is not None


def ends_at(whose: str | None) -> int | None:
    """When a pause with this text (`whose_pause`) ends by itself, in seconds since 1970. None for
    one that lasts until somebody ends it, and for none."""
    found = _WITH_AN_END.fullmatch(whose or "")
    return None if found is None else int(found[1])


def paused_until(flag: Path) -> float | None:
    """When the pause that is in force ends by itself, as `ends_at` says it."""
    return ends_at(whose(flag))


def _in_force(text: str | None, now: float) -> str | None:
    """What stands at the moment `now` of a pause whose flag has this text: the text, or None where
    the time of the pause is over.

    Where the clock was set back to before its beginning, the pause begins anew by the new clock and
    for the same time. An end that came early would have recorded what the person wanted unrecorded.
    So the pause lasts about twice as long as they asked for at the most, and never less."""
    found = _WITH_AN_END.fullmatch(text or "")
    if found is None:
        return text
    until, since = int(found[1]), int(found[2])
    if since - now > CORRECTED_SECONDS:
        return _for_a_time(now + until - since, now)
    return None if now >= until else text


def _for_a_time(until: float, now: float) -> str:
    """The text of a pause from `now` to `until`, in whole seconds that hold all of it."""
    return f"until {math.ceil(until)} since {int(now)}"


def let_go(flag: Path, now: float) -> bool:
    """Remove the flag of a pause whose time is over, and say whether that was done. The recorder
    asks this before it looks at the flag, in every pass. So no other program has to live until
    then, and a computer that sleeps or is off at that moment records again with the recorder's
    next pass. A pause that begins anew because the clock was set back (`_in_force`) gets its new
    text here.

    The flag is moved aside and read once more before it is removed. A pause that the person makes
    after the first look is put back, and not removed for the one before it."""
    text = _text(flag)
    stands = _in_force(text, now)
    if stands == text:
        return False
    if stands is not None:
        files.write_atomic(flag, stands)
        return False
    aside = flag.with_name(f"{flag.name}.{secrets.token_hex(4)}.tmp")
    try:
        files.patiently(os.replace, flag, aside)
    except FileNotFoundError:
        return False        # the person has resumed meanwhile
    if _in_force(_text(aside), now) is None:
        return files.remove(aside)
    files.patiently(os.replace, aside, flag)
    return False


def pause(flag: Path, until: float | None = None) -> None:
    """Pause recording for the person, until the person resumes it or, where `until` is given,
    until that moment. `flag` is `paused_flag`, which the recorder has from its settings.

    What it held before does not count any more. So a pause that `pause_for` made is the person's
    from now on, and does not end with the work that it was made for.

    The recorder follows it as soon as the flag is there. That a loss of power does not end the
    pause is seen to after that, because a busy disk can take many seconds for it. What such a loss
    leaves of the flag in between reads as a pause as well."""
    files.write_atomic(flag, "" if until is None else _for_a_time(until, time.time()),
                       lasting=False)
    with contextlib.suppress(FileNotFoundError):        # it was ended in that moment
        files.patiently(files.write_out, flag, True)


def resume(flag: Path) -> None:
    """End the pause for the person, whosever it is. `flag` is `paused_flag`.

    The moment is noted first. The recorder can be about to pause, because the person has just
    stopped it at a sign of the desktop (`stopped`), and then there is no flag to remove yet. A disk
    that takes no note keeps nobody from resuming, and where the directory of the flag is not there,
    no recorder has run and none is made for the note."""
    with contextlib.suppress(OSError):
        if flag.parent.is_dir():
            files.write_atomic(resumed_note(flag), str(time.time()), lasting=False)
    files.remove(flag)


def resumed_note(flag: Path) -> Path:
    """The file that says when the person has resumed last, in seconds since 1970."""
    return flag.with_name("resumed")


def _resumed_since(flag: Path, at: float) -> bool:
    """Whether the person has resumed after the moment `at`. A moment that is still to come was
    noted before the clock was set back, and does not tell."""
    try:
        return at < float(files.read_text(resumed_note(flag), errors="replace")) <= time.time()
    except (OSError, ValueError):
        return False


def stopped(flag: Path, at: float) -> None:
    """Pause recording for a person who has stopped it at a sign of the desktop, at the moment `at`
    in seconds since 1970. Some seconds pass until the recorder knows that it was the person and no
    lock. Where they have resumed in that time, that is their last word, and nothing is paused.

    The note is read once more behind the pause. A resume that came in between has written it before
    it looked for the flag, so one of the two always sees the other."""
    if _resumed_since(flag, at):
        return
    pause(flag)
    if _resumed_since(flag, at):
        files.remove(flag)


def pause_for(dirs: paths.Dirs, whose: str) -> bool:
    """Pause recording for a work of JobOS, whose name `whose` the flag then holds. False where
    it is paused already, and then that pause is left as it is. Whoever does the work ends its
    pause (`end_pause_of`). Where that program is gone, another one can tell by the name that the
    pause is not the person's, and end it.

    The flag appears with its text in it. A program that is ended in between, or a disk that is
    full, leaves none that would read as the person's.
    """
    if is_paused(dirs):
        return False
    files.write_atomic(paused_flag(dirs), whose)
    return True


def end_pause_of(dirs: paths.Dirs, whose: str) -> None:
    """End the pause that `pause_for` made for `whose`. One that is the person's by now, or that
    of another work, goes on."""
    if whose_pause(dirs) == whose:
        files.remove(paused_flag(dirs))


class Undated(OSError):
    """Nobody can tell which of the recordings of this computer were made for the pairing in force.
    It names the file that would say it, as an error of the system does. Whoever meets it sends
    nothing."""

    def __str__(self) -> str:
        return paths.refused(self)


def ring_dir(dirs: paths.Dirs) -> Path:
    """The ring: where the recorder writes its segments and the uploader finds them.

    The recorder's settings file may name another place than the default, and whoever reads
    the ring has to look where the recorder writes. Where that file is damaged, or names no path,
    this is the default place, and the recordings may lie elsewhere (`ring_unknown`).
    """
    settings, _why = _recorder_settings(dirs)
    root = settings.get("root")
    return Path(root) if isinstance(root, str) and root else dirs.data / "ring"


def ring_note(dirs: paths.Dirs) -> Path:
    """The file in which a recorder notes the ring that it has claimed (`supervisor.Ring.note`)."""
    return dirs.state / "recorder-ring.json"


def noted(note: Path | str) -> dict[str, str]:
    """What a recorder has written into the file `note`, each by its whole path: `ring`, the
    directory that it has claimed, and `root`, the one that its settings named at its start. They
    differ while it waits for that one. The recorder of an earlier JobOS has written no `root`.
    Empty where there is no such file, or none that can be read.

    Whether a recorder runs in the ring, only the lock there tells: one that was killed leaves its
    note."""
    try:
        said = files.read_json(note)
    except OSError:
        return {}
    found = said if isinstance(said, dict) else {}
    return {word: found[word] for word in ("ring", "root") if isinstance(found.get(word), str)}


def is_claimed(ring: Path | str) -> bool:
    """Whether a recorder holds the lock on the ring in the directory `ring`. No where the lock does
    not tell, or cannot be asked."""
    from jobos.client.recorder import supervisor

    try:
        return bool(supervisor.claimed(ring))
    except (OSError, ValueError):       # a `ValueError` is that of a name that no file can have
        return False


def recorder_dir(dirs: paths.Dirs) -> Path:
    """Where a recorder that runs has its lock and its status: in the ring that it has noted. It
    goes by the settings that it was started with, and a person who has changed them since has to be
    able to end it.

    Where no recorder holds a ring that is noted, the settings of this moment tell the directory:
    the ring, or the default one, in which a recorder waits while the directory that its settings
    name is not there (`supervisor.Ring`). One that waits and has made no note is found there also
    where they name another directory by now."""
    ring = noted(ring_note(dirs)).get("ring")
    if ring is not None and is_claimed(ring):
        return Path(ring)
    named, default = ring_dir(dirs), dirs.data / "ring"
    if named == default or not os.path.isdir(named):
        return default
    return default if is_claimed(default) else named


def earlier_ring(dirs: paths.Dirs) -> Path | None:
    """The directory that the recorder records into, where its settings have been changed since its
    start and name another one by now. For as long as they do, nothing of what it records there is
    delivered or deleted. None where it records into the ring that they name, where it waits for its
    ring and records nothing, and where no recorder runs."""
    at = recorder_dir(dirs)
    if os.path.realpath(at) == os.path.realpath(ring_dir(dirs)) or not is_claimed(at):
        return None
    status = files.read_json(at / "status.json")
    return None if isinstance(status, dict) and status.get("ring_away") else at


def recorder_root(dirs: paths.Dirs) -> Path:
    """The ring for which the recorder that runs was started, also while it waits for that one.
    Windows knows the recorder by it (`windows.names`).

    Where the recorder has not noted it, this is the directory that it records into, or the ring
    that the settings name now. For one that waits that is right as long as they are as they were at
    its start."""
    found = noted(ring_note(dirs))
    ring, root = found.get("ring"), found.get("root")
    if ring is not None and root is not None and is_claimed(ring):
        return Path(root)
    return earlier_ring(dirs) or ring_dir(dirs)


def ring_unknown(dirs: paths.Dirs) -> str | None:
    """Why it cannot be told whether the recordings of this computer are in `ring_dir`, in
    sentences that end with what the person can do. None where it can.

    It cannot where the recorder's settings file is damaged, where it does not name the ring by
    its whole path, and where the directory that it names is not there. A path that is not whole
    is taken from the directory that the recorder was started in, which another program does not
    know. The default ring that is not there is one into which nothing was recorded.
    """
    settings, why = _recorder_settings(dirs)
    if why is not None or "root" not in settings:
        return why
    return not_found(settings["root"], dirs.config / "recorder.json")


def not_found(root: object, file: Path | str) -> str | None:
    """What `ring_unknown` says of a ring that the settings in `file` put into `root`."""
    if not isinstance(root, str) or not Path(root).is_absolute():
        return (f"`root` in {file} does not name a directory by its whole path. Correct the "
                "setting.")
    if not os.path.isdir(root):
        return (f"The directory that `root` in {file} names is not there: {root}. Attach the "
                "volume that it is on, or correct the setting.")
    return None


def _recorder_settings(dirs: paths.Dirs) -> tuple[dict, str | None]:
    """What the recorder's settings file holds, and why it holds no settings. Without such a file
    there are none and no reason. One that the system refuses raises its `OSError`, and the command
    ends with the name of the file."""
    path, nothing = dirs.config / "recorder.json", object()
    settings = files.read_json(path, default=nothing)
    if settings is nothing and not os.path.exists(path):
        return {}, None
    if not isinstance(settings, dict):
        return {}, (f"{path}, which can name another directory for the recordings, does not hold a "
                    "JSON object. Correct the file.")
    return settings, None


def recorded_for_file(dirs: paths.Dirs) -> Path:
    return dirs.state / "recorded-for.json"


def recorded_for(dirs: paths.Dirs) -> dict | None:
    """The server and the job's slug that the ring's recordings were made for, if noted."""
    return _whose(files.read_json(recorded_for_file(dirs)))


def _whose(noted: object) -> dict | None:
    """The server and the job that a note names, None for one that does not name both."""
    try:
        return {"server": str(noted["server"]), "job": str(noted["job"])}
    except (TypeError, KeyError):
        return None


def keep(dirs: paths.Dirs) -> None:
    """Note that the person keeps the recordings in the ring while JobOS goes from this computer.
    They are an earlier pairing's from then on, whichever comes: none sends them, and none removes
    what a server has of them (`run.set_aside`). The pairing in force goes on as before, because
    only the next one asks for this."""
    path = recorded_for_file(dirs)
    noted = files.read_json(path)
    whose = {} if _whose(noted) is None else {**noted, "since": _since(noted, path)}
    files.write_json(path, {**whose, "kept": True})


def is_kept(dirs: paths.Dirs) -> bool:
    """Whether the person keeps the recordings in the ring as they are (`keep`)."""
    return _says_kept(files.read_json(recorded_for_file(dirs)))


def _says_kept(noted: object) -> bool:
    return isinstance(noted, dict) and noted.get("kept") is True


def records_for(pairing: Pairing) -> dict:
    """What `recorded_for` says while `pairing` is the pairing."""
    return {"server": pairing.server, "job": str(pairing.job.get("slug", ""))}


_PAIR_ANEW = "`jobos client leave` and `jobos client join` pair this computer anew"


def recorded_since(dirs: paths.Dirs, pairing: Pairing) -> int:
    """From which second on the recordings of this computer are those of `pairing`, in seconds
    since 1970 by this computer's clock. The name of a recording says in which one it began.

    The note of whom this computer records for says it (`save`). One that an earlier JobOS wrote
    does not say it, and neither does a damaged one. Then it is the time at which the file was last
    written: `save` alone writes it, and nothing is recorded under a pairing before its note is
    there.

    Raises `Undated` where the note is about another pairing, or where there is none, and the
    `OSError` of the system where it cannot be read. A pairing is saved before its note. So the
    loop of a running recorder can meet the one of now beside the note of the one before.
    """
    path = recorded_for_file(dirs)
    noted = files.read_json(path)
    whose = _whose(noted)
    if whose is not None and whose != records_for(pairing):
        raise Undated(errno.EINVAL, "it is about another job or another server than this computer "
                                    "is paired with, so it does not say which recordings are for "
                                    f"this one, and nothing is sent. {_PAIR_ANEW}", str(path))
    try:
        return _since(noted if whose is not None else None, path)
    except FileNotFoundError:
        raise Undated(errno.ENOENT, "it is not there. It says since when this computer records for "
                                    f"its job, and nothing is sent without it. {_PAIR_ANEW}",
                      str(path)) from None


def _since(noted: dict | None, path: Path) -> int:
    """The moment that the note says, which was read from `path`, or else the time of that file."""
    since = noted.get("since") if noted is not None else None
    # `isinstance` takes true and false for numbers.
    return since if type(since) is int else int(os.stat(path).st_mtime)


def recorded_before(dirs: paths.Dirs, start: int) -> str | None:
    """The job that a recording was made for which began in the second `start` and before the
    pairing in force: that of the pairing before, where the recording is not older than that one as
    well. None where the note does not tell it."""
    noted = files.read_json(recorded_for_file(dirs))
    before = noted.get("before") if _whose(noted) is not None else None
    whose = _whose(before)
    if whose is None or type(before.get("since")) is not int or start < before["since"]:
        return None
    return whose["job"]


def load(dirs: paths.Dirs) -> Pairing | None:
    found = files.read_json(settings_file(dirs))
    try:
        return Pairing(server=str(found["server"]), client=str(found["client"]),
                       token=str(found["token"]), job=dict(found["job"]))
    except (TypeError, KeyError, ValueError):
        return None


def save(dirs: paths.Dirs, pairing: Pairing) -> None:
    """Keep the pairing. The flag comes last: with it the recorder starts to record, and by
    then the note of whom it records for has to be right.

    The recordings of this computer are the pairing's from now on. Where the note names the same
    server and the same job already, they are the pairing's from the moment that it says, and what
    an earlier pairing has left in the ring goes with this one. A moment that is still to come does
    not go on: a clock wrote it that has been set back since, and until then nothing would be sent.

    Where the note names another server or another job, or the person keeps what was recorded until
    now (`keep`), it goes on to say from which moment to which those were recorded for
    (`recorded_before`).
    """
    path, now = recorded_for_file(dirs), int(time.time())
    noted = files.read_json(path)
    whose = _whose(noted)
    if whose is None:
        since, before = now, None
    elif whose == records_for(pairing) and not _says_kept(noted):
        since, before = min(now, _since(noted, path)), noted.get("before")
    else:
        since, before = now, {**whose, "since": _since(noted, path)}
    files.write_json(settings_file(dirs), asdict(pairing), private=True)
    files.write_json(path, {**records_for(pairing), "since": since,
                            **({} if before is None else {"before": before})})
    files.write_atomic(paired_flag(dirs), pairing.job.get("slug", "") + "\n")


def renamed(dirs: paths.Dirs, current: Pairing, job: object) -> None:
    """Keep the name that the job has now. `job` is what the server said of it in its answer to a
    report under the pairing `current`. Nothing is written where that one is no longer in force."""
    name = job.get("name") if isinstance(job, dict) and job.get("slug") == current.job.get(
        "slug") else None
    if (isinstance(name, str) and name and name != current.job.get("name")
            and load(dirs) == current):
        files.write_json(settings_file(dirs), asdict(
            replace(current, job={**current.job, "name": name})), private=True)


def clear(dirs: paths.Dirs) -> None:
    """Forget the server. The flag goes first, so that recording stops even if the rest fails."""
    for path in (paired_flag(dirs), settings_file(dirs)):
        files.remove(path)
