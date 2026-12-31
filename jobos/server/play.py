"""Playing: one picture recording with its sound, as a file a browser plays.

The archive keeps the picture and the sound of a computer as separate Matroska files, and
browsers play neither. For a moment, `recording` makes one MP4 file of the picture segment
that holds it:

- the picture is copied as it was recorded, so making the file costs little and loses
  nothing;
- every sound segment of the same computer that overlaps the picture's time is laid under
  it, each where the difference between the two files' starts puts it, and both of its
  sides, what the computer played and its microphone, are mixed into one AAC stream;
- that stream is as long as the picture: silent where there is no sound, and cut where the
  sound goes on.

The file is made for a player that has all of it: the index stands at its beginning. It is
written to a directory of the server's own, below its state directory, and belongs to whoever
asked for it, who removes it. Nothing that is made here is kept, so that no copy of a recording
outlives the recording itself. A server that ends has `stop` end the programs that are still
making a file and remove every file that was made and is still there. What stays all the same,
because a server was killed outright or because Windows removes no file that a program has open,
goes when a server starts again (`begin`). The name of a file says of which job its recording is
and when that began, so that whoever deletes a recording knows whether a file made of it is still
there (`left`).

A paired computer decides what bytes an archived file holds. Every file is therefore given
to `ffmpeg` and to `ffprobe` as Matroska and as a local file (`archive.ffmpeg_input`), each
as an input of its own. No list of files is written for either program to follow.
"""

from __future__ import annotations

import json
import logging
import os
import re
import struct
import subprocess
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import BinaryIO, Callable, Collection

from jobos import files, programs, ring
from jobos.server.archive import Archive, begins, ffmpeg_input
from jobos.server.store import Store
from jobos.server.timeline import LATE_SECONDS, TimelineError, absent, holding

log = logging.getLogger("jobos.server")

AT_ONCE = 2
"""How many files are made at a time. A further request waits for its turn: making one takes
a processor for a moment, and a page that asks for many must not take them all."""

PLAY_SECONDS = 120
"""How long making one file may take before it is given up. The sound of five minutes is
decoded and encoded in a few seconds."""

PROBE_SECONDS = 30
"""How long `ffprobe` may take to say which streams a sound segment has."""

POLL = 0.2
"""Seconds between two looks at whether the asker is still there."""

ENDED_SECONDS = 5.0
"""How long `stop` waits for a program that it has ended to be gone. The files are removed
after that: Windows removes no file that a program has open."""

RATE = 48000
"""Samples a second in the sound of the file. Recorders write Opus, which is decoded at this
rate, so shifts counted in samples are exact."""

SILENCE_SECONDS = 2 * ring.PERIOD
"""How long the silence is that the sound of a file is mixed onto: twice a period, which no
picture segment reaches. `-shortest` ends the file with the picture, and the silence has an
end all the same, because ffmpeg has been seen not to end without one: with silence that
never ends, ffmpeg 7.1 went on encoding it after the picture and the file had ended, about
once in 6,500 runs on a busy computer, until `PLAY_SECONDS` were over."""

_slots = threading.BoundedSemaphore(AT_ONCE)

# The programs that were started here and have not been seen to end, and the files that are
# being made or sent, so that `stop` can end the ones and remove the others.
_lock = threading.Lock()
_programs: set[subprocess.Popen] = set()
_files: set[Path] = set()
_stops = 0
"""How often `stop` was called. A making that began before a call has nothing made after
it."""

_UNWANTED = "nobody waits for the recording any more"

_where: Path | None = None
"""The directory in which the files are made. A server that starts says which it is (`begin`), so
that nobody who asks for a recording has to. None in a program that is no server, where nothing is
made."""

_NAME = re.compile(r"jobos-play-(.+)-([0-9]+)-[^-]+\.mp4")
"""How a file is named: the job, the moment at which its picture recording began, and characters
that tell it from others, none of which is a hyphen."""

_OF_AN_EARLIER_JOBOS = "jobos-play-*.mp4"
"""How the files were named that an earlier JobOS made in the system's temporary directory."""


@dataclass(frozen=True)
class Recording:
    """A file to play. `path` is a temporary file that whoever asked for it removes, with
    `remove`."""
    path: Path
    start: int
    """When the file begins, in seconds since 1970."""
    seconds: float
    """How long it is."""
    at: float
    """The second of the file at which the moment asked for lies."""


def begin(state: Path) -> None:
    """For a server that starts, before it answers anybody: have the files made in a directory
    below its state directory `state`, and remove everything that an earlier server left there.

    What such a file is of can have been deleted since, by a deletion that was done before the
    file was left. So none is kept, whatever the records say. An earlier JobOS made the files in
    the system's temporary directory, where nobody else looks for them any more: those of this
    account go as well. One that cannot be removed now is said in the log, and the next start
    tries it again.
    """
    global _where
    # Written in one way: `left` knows the files that are in use by their paths.
    _where = Path(os.path.abspath(state)) / "play"
    try:
        old = [path for path in Path(tempfile.gettempdir()).glob(_OF_AN_EARLIER_JOBOS)
               if _of_this_account(path)]
    except OSError:
        old = []            # there is no such directory, or nobody can look into it
    for path in (*(_there() or ()), *old):
        _drop(path)


def _there() -> list[Path] | None:
    """What lies in the directory in which the files are made. None where the system does not say
    it, which stands in the log then."""
    try:
        return [_where / name for name in sorted(os.listdir(_where))] if _where else []
    except FileNotFoundError:
        return []           # nothing was made yet
    except OSError as error:
        log.warning("%s, in which recordings are made to be played, cannot be looked into: %s",
                    _where, error)
        return None


def _of_this_account(path: Path) -> bool:
    """Whether a file in the temporary directory is this account's. On Windows each account has a
    directory of its own there."""
    try:
        return os.name != "posix" or os.lstat(path).st_uid == os.getuid()
    except OSError:
        return False        # it has gone since


def _drop(path: Path) -> bool:
    """Remove a file that nobody here makes or sends. Returns whether it is gone. One that cannot
    be removed now, as a file that another program has open on Windows, is said in the log."""
    try:
        files.remove(path)
    except OSError as error:
        log.warning("a recording that was made to be played stays at %s: %s", path, error)
        return False
    return True


def recording(store: Store, archive: Archive, job: str, at: int,
              clients: Collection[str] | None = None, ffmpeg: str = "ffmpeg",
              gone: Callable[[], bool] | None = None) -> Recording:
    """The picture recording of the job that holds the moment `at`, with its sound, as an
    MP4 file.

    The recording is one of the files from which `timeline.frame` takes the picture of the
    moment (`timeline.holding`): the one that was being written at the moment, or, where
    that one ended before it, the one that began within `LATE_SECONDS` after, which is
    then played from its start. So whoever played a file to its end asks for the moment at
    which it ended and gets the file that follows, also where that is one of the computer's
    next pairing. `clients` narrows the question to the pairings with these identifiers, and
    where one pairing is named the file that follows is one of that pairing. The errors are
    those of `frame` too: `no_picture`, `several_clients`, and `not_kept` for a picture that
    the server has deleted, for its age or at a person's word.

    `gone` is asked while the file is made and says whether the asker is still there. Once
    it is not, the making is ended and `ConnectionAbortedError` is raised. A making that
    had begun when `stop` was called ends the same way.
    """
    began = _stops

    def unwanted() -> bool:
        """Whether nobody waits for the file any more."""
        return _stops != began or (gone is not None and gone())

    for segment in holding(store, job, at, clients):
        if segment["pruned_at"] is not None:
            raise TimelineError("not_kept", "the picture of that time is no longer kept; "
                                "the server's setting keep_video_days says for how many "
                                "days video stays")
        while not _slots.acquire(timeout=POLL):
            if unwanted():
                raise ConnectionAbortedError(_UNWANTED)
        try:
            path = _made(store, archive, job, segment, ffmpeg, unwanted)
        finally:
            _slots.release()
        if path is None:
            continue
        seconds = length(path)
        offset = max(0.0, float(at - segment["start"]))
        if seconds and offset < seconds:
            return Recording(path, segment["start"], seconds, offset)
        remove(path)        # the file ended before the moment
    raise absent(store, job, at, clients, "the recording had stopped by that moment")


def _made(store: Store, archive: Archive, job: str, segment: dict, ffmpeg: str,
          gone: Callable[[], bool] | None) -> Path | None:
    """The MP4 file of one picture segment with its sound; None where ffmpeg made none of
    it, as of a file that is not a recording."""
    picture = archive.path(job, segment["client"], segment["name"])
    # Looked up for every file: an ffmpeg that was installed while the server ran is found.
    program = programs.find(ffmpeg) or ffmpeg
    sounds = laid(archive, job, segment, _sounds(store, job, segment),
                  lambda path: _streams(path, programs.ffprobe_for(ffmpeg)))
    where = files.private_dir(_where)
    with _lock:
        # Made and noted in one step: `left` takes a file that is not noted for one that nobody
        # here has made.
        handle, name = tempfile.mkstemp(prefix=f"jobos-play-{job}-{segment['start']}-",
                                        suffix=".mp4", dir=where)
        target = Path(name)
        _files.add(target)
    os.close(handle)
    try:
        status = run(command(program, picture, sounds, target), gone)
    except FileNotFoundError:
        remove(target)
        raise TimelineError("no_ffmpeg", "ffmpeg was not found on the server; playing a "
                                         "recording needs it") from None
    except BaseException:
        remove(target)
        raise
    if status != 0 or not target.stat().st_size:
        remove(target)
        return None
    return target


def _sounds(store: Store, job: str, segment: dict) -> list[dict]:
    """The sound segments of the computer that may overlap the picture segment's time.

    How long either file is, only the file knows. A segment reaches at most `LATE_SECONDS`
    past its period, and where its client said when it ended, it ended then. A sound
    segment that is taken and does not overlap after all adds nothing to the file.
    """
    start = segment["start"]
    last = ring.period_end(start) + LATE_SECONDS
    found = []
    for sound in store.segments(job, start - ring.PERIOD - LATE_SECONDS, last, ring.AUDIO):
        ended = sound["ended"]
        if ended is None:
            ended = ring.period_end(sound["start"]) + LATE_SECONDS
        if (sound["client"] == segment["client"] and sound["pruned_at"] is None
                and ended > start):
            found.append(sound)
    return found


def laid(archive: Archive, job: str, segment: dict, sounds: list[dict],
         streams: Callable[[Path], list[float]]) -> list[tuple[Path, int, list[float]]]:
    """The sound segments `sounds` as `command` takes them, to be laid under a picture segment: of
    each its file, how many seconds after the picture it began, and how many seconds after that
    each of its sound streams begins. `streams` says the last of a file. One that has none is left
    out."""
    found = []
    for sound in sounds:
        path = archive.path(job, sound["client"], sound["name"])
        late = streams(path)
        if late:
            found.append((path, sound["start"] - segment["start"], late))
    return found


STREAMS = "-show_entries", "stream=index,codec_type,start_time", "-of", "json"
"""What ffprobe is asked of a sound segment, for `starts`."""


def starts(said: str) -> list[float]:
    """How many seconds after the first of them each sound stream of a segment begins, in the order
    of the streams, from what ffprobe `said` to `STREAMS`. A recorder writes two, the far side and
    the near one. There is none where it said nothing, as of a file that is no recording."""
    try:
        return list(begins(json.loads(said or "{}").get("streams") or []).values())
    except ValueError:
        return []


def _streams(path: Path, ffprobe: str) -> list[float]:
    """The `starts` of a sound segment."""
    command = [ffprobe, "-v", "error", *STREAMS, *ffmpeg_input(path)]
    try:
        # A complaint names the path of the file, in an encoding that need not be the one that
        # Python takes here by itself. Nothing reads it.
        done = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=PROBE_SECONDS, **programs.quiet())
    except FileNotFoundError:
        raise TimelineError("no_ffprobe", f"{ffprobe} was not found on the server; the sound "
                                          "of a recording is read with it") from None
    except (OSError, subprocess.SubprocessError):
        return []
    return starts(done.stdout) if done.returncode == 0 else []


def command(ffmpeg: str, picture: Path, sounds: list[tuple[Path, int, list[float]]],
            target: Path) -> list[str]:
    """What ffmpeg is started with to make `target` of a picture segment and its `sounds`:
    of each the path, how many seconds after the picture file it began (before it, where
    the number is negative), and how many seconds after that each of its streams begins.

    The sound is mixed onto silence that is longer than any picture segment
    (`SILENCE_SECONDS`), so there is sound for the whole picture whatever the files hold,
    and `-shortest` ends the file with the picture. A stream that began before the picture
    loses its beginning, and one that began after it is preceded by silence, both counted
    in samples. The streams are added and not averaged: a side that is silent would
    otherwise halve the other.
    """
    words = [ffmpeg, "-v", "error", "-nostdin", "-y", *ffmpeg_input(picture)]
    graph = [f"anullsrc=r={RATE}:cl=mono:d={SILENCE_SECONDS}[silence]"]
    mixed = ["[silence]"]
    for number, (path, shift, streams) in enumerate(sounds, start=1):
        words += ffmpeg_input(path)
        for stream, late in enumerate(streams):
            begin = round((shift + late) * RATE)
            placed = f"atrim=start_sample={-begin}" if begin < 0 else f"adelay={begin}S:all=1"
            graph.append(f"[{number}:a:{stream}]aresample={RATE},"
                         f"aformat=channel_layouts=mono,{placed}[s{number}x{stream}]")
            mixed.append(f"[s{number}x{stream}]")
    graph.append(f"{''.join(mixed)}amix=inputs={len(mixed)}:duration=first:normalize=0"
                 ":dropout_transition=0[sound]")
    return [*words, "-filter_complex", ";".join(graph),
            "-map", "0:v:0", "-map", "[sound]", "-c:v", "copy",
            "-c:a", "aac", "-b:a", "96k", "-ac", "1", "-shortest",
            # Nothing but the picture and the sound goes from a client's files into this one.
            "-map_metadata", "-1", "-map_chapters", "-1",
            "-movflags", "+faststart", "-f", "mp4", str(target)]


def run(command: list[str], gone: Callable[[], bool] | None = None) -> int:
    """Run a program to its end and return its exit status.

    It is ended, and `ConnectionAbortedError` raised, as soon as `gone` says that the asker
    is no longer there: nobody waits for what it makes. Where `gone` says so before the
    start, it is not started. It is ended after `PLAY_SECONDS` too, which is the error
    `timeout`. While it runs it is one of the programs that `stop` ends.
    """
    with _lock:
        # Asked and started in one step, as `stop` counts and looks in one: a program is
        # either among those that `stop` ends or is not started after it.
        if gone is not None and gone():
            raise ConnectionAbortedError(_UNWANTED)
        process = subprocess.Popen(command, stdin=subprocess.DEVNULL,
                                   stdout=subprocess.DEVNULL, stderr=subprocess.PIPE,
                                   **programs.quiet())
        _programs.add(process)
    deadline = time.monotonic() + PLAY_SECONDS
    try:
        while True:
            try:
                _, said = process.communicate(timeout=POLL)
            except subprocess.TimeoutExpired:
                if gone is not None and gone():
                    raise ConnectionAbortedError(_UNWANTED) from None
                if time.monotonic() >= deadline:
                    raise TimelineError("timeout", "making the recording playable took too "
                                                   "long") from None
                continue
            if process.returncode != 0:
                # A program that `stop` ended has made nothing, and its status is not
                # taken for a recording that cannot be played.
                if gone is not None and gone():
                    raise ConnectionAbortedError(_UNWANTED)
                lines = said.decode("utf-8", "replace").strip().splitlines()
                log.info("%s ended with status %s: %s", Path(command[0]).name,
                         process.returncode, lines[-1][:200] if lines else "it said nothing")
            return process.returncode
    finally:
        with _lock:
            _programs.discard(process)
        if process.poll() is None:
            process.kill()
            process.communicate()


def remove(path: Path | str) -> None:
    """Remove a file that `recording` made. Whoever was given the file calls this once it is sent
    or not wanted. It is in use no longer then, also where it could not be removed, as Windows
    removes none that a program has open: `left` takes such a file, or the next start."""
    try:
        files.remove(path)
    finally:
        with _lock:
            _files.discard(Path(path))


def left(job: str, first: int, last: int) -> bool:
    """Whether no file is there any more that was made of a recording of `job` and may hold
    something that was recorded from the moment `first` up to and including `last`: the picture
    recording of one began in time for that, or the sound that was laid under it did.

    One that nobody here uses is removed. One that is being made or sent is not taken from its
    request, which removes it when it is over, and until then the answer is no. It is no as well
    where a file cannot be removed now or the directory cannot be looked into, and the log says
    which."""
    there = _there()
    with _lock:
        # Read after the look: a file that is made between the two is in use and not left over.
        used = set(_files)
    gone = there is not None
    for path in there or ():
        named = _NAME.fullmatch(path.name)
        if (named is None or named[1] != job
                or not ring.may_hold(int(named[2]), None, first, last + 1)):
            continue
        if path in used or not _drop(path):
            gone = False
    return gone


def stop() -> None:
    """End every program that `run` waits for, and remove every file that was made here
    and is still there. A server does this when it ends: the threads of its requests are
    abandoned then, and would do neither.

    A making that had begun ends with `ConnectionAbortedError` and has nothing more made
    or started. One that begins afterward is made as any other.
    """
    global _stops
    with _lock:
        _stops += 1
        running, made = list(_programs), list(_files)
    for process in running:
        try:
            process.kill()
        except OSError:
            pass
    for process in running:
        try:
            process.wait(ENDED_SECONDS)
        except subprocess.TimeoutExpired:
            pass
    for path in made:
        try:
            remove(path)
        except OSError as error:
            log.warning("a recording that was made to be played stays at %s: %s", path,
                        error)


def length(path: Path | str) -> float | None:
    """How long an MP4 file says it is, in seconds: the duration in its movie header over
    the header's time scale. None for a file that states none."""
    with open(path, "rb") as file:
        movie = _box(file, b"moov", 0, os.fstat(file.fileno()).st_size)
        header = _box(file, b"mvhd", *movie) if movie else None
        if header is None:
            return None
        file.seek(header[0])
        data = file.read(min(32, header[1] - header[0]))
    # The header's first byte is its version. Version 1 keeps its two dates and the
    # duration in eight bytes each, version 0 in four.
    if data[:1] == b"\x01" and len(data) >= 32:
        scale, duration = struct.unpack(">IQ", data[20:32])
    elif data[:1] == b"\x00" and len(data) >= 20:
        scale, duration = struct.unpack(">II", data[12:20])
    else:
        return None
    return duration / scale if scale and duration else None


def _box(file: BinaryIO, kind: bytes, start: int, end: int) -> tuple[int, int] | None:
    """Where the content of the first box of `kind` lies among the boxes that fill the
    file from `start` to `end`; None where there is no such box."""
    at = start
    while at + 8 <= end:
        file.seek(at)
        size, name = struct.unpack(">I4s", file.read(8))
        head = 8
        if size == 1 and at + 16 <= end:    # the size follows the name, in eight bytes
            size, head = struct.unpack(">Q", file.read(8))[0], 16
        elif size == 0:                     # the box reaches to the end
            size = end - at
        if size < head or at + size > end:
            return None
        if name == kind:
            return at + head, at + size
        at += size
    return None
