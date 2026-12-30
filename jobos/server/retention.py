"""How long video is kept: the pass that deletes old picture segments from the archive.

Video is most of what an archive holds. With the recorder's defaults, at 1920 by 1080 pixels
and ten pictures a second at most, eight hours of a desk at work come to about three gigabytes
of it, and eight hours of a still screen to a third of one, on Debian 13 with GNOME on Wayland.
So the server's setting `keep_video_days` limits the picture segments alone: while the server
runs, those whose period ended more than that many days ago are deleted, at its start and then
once an hour. The file goes and its row in the records stays, with a note of when, so the
timeline still shows that the computer was recorded then, and a question for the screen of such
a moment is answered with what happened to it. Sound segments are never deleted here.

Only files that the records name are deleted: each path is worked out from a row, and no
directory is ever listed to find what to remove.
"""

from __future__ import annotations

import json
import logging
import threading
import time
from typing import Callable

from jobos import ring
from jobos.server.archive import Archive, ArchiveError
from jobos.server.store import Store

DAY = 24 * 3600

EVERY = 3600.0
"""Seconds from one pass to the next."""

log = logging.getLogger("jobos.server")


def keep_days(settings: dict) -> int:
    """For how many days video is kept, from the server's settings. 0, which is also what
    leaving the setting out means, keeps it for good.

    Raises `ValueError` for a value that is there and is not a whole number of days: a
    negative number, one with a fraction, a text, `null`. This setting deletes recordings,
    so a value that could be read in two ways is neither passed over nor rounded.
    """
    if "keep_video_days" not in settings:
        return 0
    days = settings["keep_video_days"]
    if isinstance(days, bool) or not isinstance(days, int) or days < 0:
        raise ValueError("the setting keep_video_days is a whole number of days, 0 to keep "
                         f"video for good, and not {json.dumps(days)}")
    return days


def prune(store: Store, archive: Archive, days: int, now: float,
          stop: threading.Event | None = None) -> tuple[int, int]:
    """One pass: delete the picture segments whose period ended `days` days before `now`.

    Returns how many files were deleted and how many bytes that freed, and logs one line if
    it deleted any. The records are asked once for the segments and told of each deleted
    file as it goes; they are not held while a file is deleted. They are asked again for each
    segment once the pass has its name for itself (`Archive.locked`), and a row that is not
    the one that was read stays with its file: the segment was delivered anew meanwhile. A
    file that cannot be deleted now, as one that is open on Windows, stays kept in the
    records and is tried by the next pass, and a file that is gone already is noted as no
    longer kept. A row whose job, client or name the archive refuses names no file that could
    be deleted: it is logged and left as it is, and the pass goes on with the next row,
    because every pass begins with the oldest rows and would otherwise end at that one each
    time. The pass ends early once `stop` is set.
    """
    if days <= 0:
        return 0, 0
    # A segment's period has ended by the limit if the segment began before the period
    # that the limit lies in. The records find segments by when they began.
    before = int(now - days * DAY) // ring.PERIOD * ring.PERIOD
    count = freed = 0
    for segment in store.kept(ring.VIDEO, before):
        if stop is not None and stop.is_set():
            break
        try:
            # One that is being delivered anew is left to the next pass.
            with archive.locked(segment["client"], segment["name"], patience=0):
                if store.segment(segment["client"], segment["name"]) != segment:
                    continue
                size = archive.remove(segment["job"], segment["client"], segment["name"])
                store.mark_pruned(segment)
        except ArchiveError as error:
            log.warning("old video stays: the archive does not know how to name %r of %r "
                        "for the job %r (%s)", segment["name"], segment["client"],
                        segment["job"], error)
            continue
        except OSError as error:
            log.warning("old video stays for now: %s of %s could not be deleted (%s)",
                        segment["name"], segment["client"], error)
            continue
        if size is not None:
            count += 1
            freed += size
    if count:
        log.info("deleted %d picture segment%s older than %d day%s, %d bytes freed", count,
                 "" if count == 1 else "s", days, "" if days == 1 else "s", freed)
    return count, freed


def run(stop: threading.Event, store: Store, archive: Archive, days: int,
        clock: Callable[[], float] = time.time, every: float = EVERY) -> None:
    """Make a pass now and then one every `every` seconds, until `stop` is set. With no
    days there is nothing to do, and this returns at once.

    A pass that fails, because the records are busy or the disk is away, is logged, and the
    next one is made all the same.
    """
    if not days:
        return
    while not stop.is_set():
        try:
            prune(store, archive, days, clock(), stop)
        except Exception:
            log.exception("deleting old video failed; the next pass tries again")
        stop.wait(every)


def start(store: Store, archive: Archive, days: int, stop: threading.Event,
          clock: Callable[[], float] = time.time, every: float = EVERY) -> threading.Thread:
    """Run the passes in a thread of their own. Returns the thread, which ends soon after
    `stop` is set and which the caller joins before it closes the records."""
    thread = threading.Thread(target=run, args=(stop, store, archive, days, clock, every),
                              name="keep", daemon=True)
    thread.start()
    return thread
