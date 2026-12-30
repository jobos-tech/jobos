"""Whether nobody is at the server's own computer, as far as the recorder beside it tells.

The words on the screens are read with a part of one processor, so that whoever works at the
computer notices nothing of it. While nobody is there they are read with a whole one
(`jobos.server.text_pass`), and a slow computer catches up over lunch and in the night.

The recorder of the server's own home and account knows it, and says it in files that it writes for
others anyway:

- `status.json` in the ring has the word for its gate (`NOBODY`), and what it knows of a call.
- The log of the windows says since when nobody has touched a key or the mouse, once that is a
  minute (`jobos.client.front_log`). It is written every second. A file of it covers five minutes
  and goes back one minute before its beginning. The file before lies here until the server has it,
  and is in the records then.

Nobody knows whether somebody is there without a recorder beside the server, once that has ended or
is paused, and on a desktop that does not tell when a key was touched. Somebody is taken to be there
then.
"""

from __future__ import annotations

import math

from jobos import files, paths
from jobos.client import describe, front_log, leave_out, pairing
from jobos.server import timeline, transcribe
from jobos.server.store import Store

AWAY_SECONDS = 300
"""For how long nobody touches a key or the mouse of a computer at which nobody is."""

NOBODY = ("locked", "dark")
"""The words of a recorder whose screen shows nothing to anybody. A desktop turns a screen dark when
nobody has touched the computer for the time that the person has set."""


def now(store: Store, dirs: paths.Dirs) -> bool:
    """Whether nobody is at this computer: its screen is locked or dark, or nobody has touched it
    for `AWAY_SECONDS` and no call is heard. Whoever only listens in a call touches nothing."""
    try:
        status = files.read_json(pairing.ring_dir(dirs) / "status.json")
        written = describe.written(status)
        if written is None or abs(store.clock() - written) >= transcribe.FRESH_SECONDS:
            return False
        capture = status.get("capture")
        if isinstance(capture, dict) and capture.get("gate") in NOBODY:
            return True
        call = timeline.call(status.get("call"))
        if call is not None and call["ended"] is None or transcribe.in_a_call(store, dirs):
            return False
        return _untouched(store, dirs)
    except OSError:
        return False


def _untouched(store: Store, dirs: paths.Dirs) -> bool:
    """Whether nobody has touched a key or the mouse for `AWAY_SECONDS`, by the log of the windows.
    The times of the files and of the records are followed back from the last look, for as long as
    each reaches the beginning of the one after it."""
    moment, paired = store.clock(), pairing.load(dirs)
    since = moment - AWAY_SECONDS
    there = front_log.written(leave_out.kept_in(dirs) / "front")
    if not there or abs(moment - there[-1].last) >= front_log.QUIET_SECONDS:
        return False
    times, reached = [], moment
    for file in there:
        if not file.holds(since, math.inf):
            continue
        try:
            said = front_log.entry(file)
        except (FileNotFoundError, ValueError):
            continue        # the server has just got it, or it holds something else
        times += said.get("untouched", ())
        reached = said["to"]
    if paired is not None:      # after the files: one that has just gone is in the records by now
        times += store.front.touches([paired.client], since, moment)[0]
    for begins, ends in sorted(times, key=lambda time: time[1], reverse=True):
        if ends < reached:
            break
        reached = min(reached, begins)
    return reached <= since
