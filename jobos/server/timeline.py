"""The timeline: what was recorded for a job and when, and the screen at any moment of it.

Everything here is read from the archive and its index. Nothing is kept beside them, so there
is nothing that could disagree with the recordings.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

from jobos import programs, ring
from jobos.server.archive import Archive
from jobos.server.store import Store

FRAME_SECONDS = 30
"""How long cutting one picture may take before it is given up."""

LATE_SECONDS = 10
"""A writer opens the file of a new period a few seconds after the period began: it waits for
the next key frame, and what it writes has been on its way for a moment. Two or three seconds
were seen. The file of the period before goes on until then. So a segment that begins up to
this long after the one before it ended still continues it, and the picture of a moment may be
in a file that began in the period before, or in one whose name is this much later."""


class TimelineError(Exception):
    """A question the recordings cannot answer. `code` is a stable word for the caller."""

    def __init__(self, code: str, message: str, **more):
        super().__init__(message)
        self.code = code
        self.more = more


def stretches(store: Store, job: str, start: int | None = None,
              end: int | None = None) -> list[dict]:
    """The job's recordings as stretches of unbroken recording, oldest first, per client.

    Segments that follow each other without a missing period form one stretch, each
    beginning no more than `LATE_SECONDS` after the period before it ended. A stretch's `end`
    is the end of its last period: the recording stopped somewhere in that period, and only
    the file itself knows where.
    """
    by_client: dict[str, dict[int, dict]] = {}
    for segment in store.segments(job, start, end):
        period = by_client.setdefault(segment["client"], {}).setdefault(
            segment["start"], {"video_bytes": 0, "audio_bytes": 0})
        if segment["track"] == ring.VIDEO:
            period["video_bytes"] += segment["bytes"]
        elif segment["track"] == ring.AUDIO:
            period["audio_bytes"] += segment["bytes"]

    found = []
    for client, periods in by_client.items():
        current = None
        for begin in sorted(periods):
            if current is None or begin > current["end"] + LATE_SECONDS:
                current = {"client": client, "start": begin, "end": ring.period_end(begin),
                           "video_bytes": 0, "audio_bytes": 0}
                found.append(current)
            current["end"] = ring.period_end(begin)
            current["video_bytes"] += periods[begin]["video_bytes"]
            current["audio_bytes"] += periods[begin]["audio_bytes"]
    found.sort(key=lambda stretch: (stretch["start"], stretch["client"]))
    return found


def frame(store: Store, archive: Archive, job: str, at: int, client: str | None = None,
          width: int | None = None, ffmpeg: str = "ffmpeg") -> bytes:
    """The screen of the job's computer at the moment `at`, as a JPEG.

    It is the first picture recorded at or after the moment: from the file that was being
    written then, or, where that file ended just before, from one that began within
    `LATE_SECONDS` after. `client` chooses between computers when more than one recorded for
    the job around that time.
    """
    # A segment reaches at most `LATE_SECONDS` past its period, so no earlier one can hold
    # the moment. Of one client's, the latest that began at or before the moment is the one
    # that was being written, if any was.
    near = [s for s in store.segments(job, at - ring.PERIOD - LATE_SECONDS,
                                      at + LATE_SECONDS + 1, ring.VIDEO)
            if client is None or s["client"] == client]
    written: dict[str, dict] = {}
    following: dict[str, dict] = {}
    for segment in near:
        if segment["start"] <= at:
            written[segment["client"]] = segment
        else:
            following.setdefault(segment["client"], segment)
    clients = sorted(set(written) | set(following))
    if not clients:
        raise TimelineError("no_picture", "nothing was recorded for this job at that moment")
    if len(clients) > 1:
        raise TimelineError("several_clients", "more than one computer recorded then; name one",
                            clients=clients)
    for segment in (written.get(clients[0]), following.get(clients[0])):
        if segment is not None:
            path = archive.path(job, segment["client"], segment["name"])
            picture = cut_frame(path, at - segment["start"], width, ffmpeg)
            if picture:
                return picture
    raise TimelineError("no_picture", "the recording had stopped by that moment")


def cut_frame(path: Path, offset: float, width: int | None, ffmpeg: str) -> bytes:
    """One picture from a video file: the first at or after `offset` seconds in, the file's
    first for an offset before its start. Empty when the file ends earlier."""
    # Looked up for every picture: an ffmpeg that was installed while the server ran is found.
    command = [programs.find(ffmpeg) or ffmpeg, "-v", "error", "-nostdin",
               "-ss", f"{max(0.0, offset):.3f}", "-i", str(path), "-frames:v", "1"]
    if width:
        command += ["-vf", f"scale={int(width)}:-2"]
    command += ["-f", "image2pipe", "-vcodec", "mjpeg", "-q:v", "4", "-"]
    try:
        done = subprocess.run(command, capture_output=True, timeout=FRAME_SECONDS)
    except FileNotFoundError:
        raise TimelineError("no_ffmpeg", "ffmpeg was not found on the server; pictures need it")
    except subprocess.TimeoutExpired:
        raise TimelineError("timeout", "cutting the picture took too long")
    return done.stdout if done.returncode == 0 else b""
