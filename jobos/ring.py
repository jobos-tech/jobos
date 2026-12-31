"""The ring: a directory of recorded segments.

A recorder writes one file per track and period, named by the track and the moment the file
starts, in UTC:

    v-20260314T101500.mkv    video
    a-20260314T101500.mkv    audio

Periods are cut on the wall clock, so the tracks line up and a name says what the file covers
without opening it. This module knows the names and how to list a ring. It is used by the
recorder that writes a ring, the uploader that empties it and the server that keeps the files.
"""

from __future__ import annotations

import os
import re
from calendar import timegm
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Iterable, Mapping

from jobos import files

PERIOD = 300
"""Seconds one segment covers."""

VIDEO = "v"
AUDIO = "a"

QUIET = 60.0
"""Seconds without growth after which the newest segment of a track counts as closed. A writer
flushes about once a second, so a file that has been still this long is no longer written. An
older one of which nobody says more counts as closed this long after the next one began
(`closed`)."""

CLUSTER = b"\x1f\x43\xb6\x75"
"""The four bytes that open every cluster of a Matroska file. Pictures and sound are kept in
clusters, so a file without one holds a header and nothing else."""

HEADER_BYTES = 64 * 1024
"""More than the header of a segment takes: a real one has a few hundred bytes."""

_NAME = re.compile(r"^([a-z])-(\d{4})(\d{2})(\d{2})T(\d{2})(\d{2})(\d{2})\.mkv$")


def segment_name(track: str, start: float | datetime) -> str:
    """The file name of the segment of `track` that starts at `start`."""
    if not re.fullmatch("[a-z]", track):
        raise ValueError(f"a track is one lower-case letter, not {track!r}")
    if isinstance(start, datetime):
        moment = start.astimezone(timezone.utc)
    else:
        moment = datetime.fromtimestamp(int(start), timezone.utc)
    return f"{track}-{moment:%Y%m%dT%H%M%S}.mkv"


def parse_name(name: str) -> tuple[str, int] | None:
    """`(track, start)` for a segment's file name, with the start in seconds since the epoch.

    None for any other name, including one whose digits are not a date.
    """
    # The whole name: the `$` of the pattern also stands before a line feed that ends the text.
    match = _NAME.fullmatch(name)
    if not match:
        return None
    track, *numbers = match.groups()
    year, month, day, hour, minute, second = map(int, numbers)
    try:
        moment = datetime(year, month, day, hour, minute, second)
    except ValueError:
        return None
    return track, timegm(moment.timetuple())


def period_end(start: int) -> int:
    """The latest moment a segment that starts at `start` can cover.

    Segments are cut where the wall clock passes a multiple of the period. A recording that
    begins between two such moments gets a shorter first segment; every later one is whole.
    """
    return (start // PERIOD + 1) * PERIOD


LATE_SECONDS = 10
"""How far past the end of its period a segment can reach: the file of the next period is
opened some seconds after the period began, and the one before goes on until then. The
server's timeline has the measurements behind the number
(`jobos.server.timeline.LATE_SECONDS`)."""


def may_hold(start: int, ended: int | None, first: int, last: int) -> bool:
    """Whether the segment that began at `start` may hold a moment from `first` up to,
    and not including, `last`.

    `ended` is the second in which its recording ended, where that is known: the segment
    then holds every moment from its start to that second, both included. Where it is not
    known, the segment may reach the end of its period and `LATE_SECONDS` beyond.
    """
    end = period_end(start) + LATE_SECONDS if ended is None else ended
    return start < last and end >= first


@dataclass(frozen=True)
class Segment:
    name: str
    track: str
    start: int
    size: int
    mtime: float

    @property
    def end(self) -> int:
        return period_end(self.start)


def list_segments(root: Path | str) -> list[Segment]:
    """Every segment in `root`, oldest first. Other files are ignored.

    A ring is written and pruned while it is read, so a file that disappears between the listing
    and the look at its size is left out instead of failing the read. A directory that does not
    exist is an empty ring.
    """
    try:
        names = files.names(root)
    except FileNotFoundError:
        return []
    found = []
    for name in names:
        parsed = parse_name(name)
        if parsed is None:
            continue
        try:
            info = os.stat(os.path.join(root, name))
        except FileNotFoundError:
            continue
        found.append(Segment(name, parsed[0], parsed[1], info.st_size, info.st_mtime))
    found.sort(key=lambda s: (s.start, s.track))
    return found


def holds_nothing(path: Path | str) -> bool:
    """Whether the segment at `path` holds no picture and no sound.

    A writer that was started and got nothing to write, for one because the screen gave no
    picture, leaves a file with its header alone. A file larger than any header is not read to
    find out, and one that cannot be read is not said to hold nothing.
    """
    try:
        if os.path.getsize(path) > HEADER_BYTES:
            return False
        with open(path, "rb") as file:
            return CLUSTER not in file.read()
    except OSError:
        return False


def closed(segments: Iterable[Segment], now: float, quiet: float = QUIET,
           writing: Mapping[str, int] | None = None) -> list[Segment]:
    """The segments that their writer has finished, in the order given.

    `writing` has for a track the start of the segment that the recorder says it has open. Every one
    before that is finished. That one is not, however long ago it was last written: the clock can
    have been set forward by an hour a moment ago. One after it has begun since the recorder said
    so, and is finished once the next one of its track began `quiet` seconds ago.

    Of a track that is missing there nobody says it. The newest is finished then when it has not
    grown for `quiet` seconds: recording stopped, was paused, or the screen was locked. Any other is
    when the next one began `quiet` seconds ago. The recorder opens the next file before it ends the
    writer of the one before, which then writes what it has held back and the length of its file,
    and it ends a writer within seconds or kills it. The time of its last write is no sign: on
    Windows it can stay where it was for as long as the file is open.

    A segment whose name is of a moment that has still to come was begun before the clock was set
    back. It says nothing of the others: the next one after a new file, which would end that one, is
    not there yet. Itself it is finished like the newest, or at once where its last write is of a
    moment to come as well.
    """
    segments, writing = list(segments), writing or {}
    began: dict[str, int] = {}
    finished = set()
    for segment in sorted(segments, key=lambda s: s.start, reverse=True):
        open_from, still = writing.get(segment.track), now - segment.mtime
        if segment.start == open_from:
            over = False
        elif segment.start > now:
            over = not 0 <= still < quiet
        else:
            after = began.get(segment.track)
            if open_from is not None and open_from <= now:
                over = segment.start < open_from or after is not None and now - after >= quiet
            else:
                over = (still if after is None else now - after) >= quiet
        if segment.start <= now:
            began[segment.track] = segment.start
        if over:
            finished.add(segment.name)
    return [segment for segment in segments if segment.name in finished]
