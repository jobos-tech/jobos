"""Ending the pairing of this computer: the last recordings are delivered, the server is asked for
the deletions that wait and told of the end, and this computer forgets it.

`jobos client leave` does this, and whoever removes JobOS from the computer does it as well.
Nothing here prints anything. `leave` returns what became of each step, and its caller says it.
"""

from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Callable

from jobos import autostart, files, paths, proof, ring
from jobos.client import deletions, pairing, run
from jobos.client.api import Api, Refused, Unreachable
from jobos.client.reader import run as reader_run

LEAVE_SECONDS = 30
"""How long the last recordings are given to reach the server before the pairing ends."""


@dataclass(frozen=True)
class Left:
    """What became of a leaving."""

    known: pairing.Pairing | None
    """The pairing that has ended, with the job that it was for. None where this computer was not
    paired."""
    server: str | None
    """What became of telling the server, in a word of `Api.leave`. None where there was none to
    tell."""
    deletions: list[deletions.Deletion]
    """The deletions that waited for the server and that it did not take, each with the reason.
    Nobody can ask for them any more: what it has of those stretches is its owner's to delete."""
    recordings: list[ring.Segment]
    """What is still in the ring and no server has."""
    still: run.Standstill | None
    """Why the server does not have it, where that was noted (`run.standstill`)."""
    paused: bool
    """Whether recording was paused here for the delivery. That pause has ended."""
    unknown: str | None = None
    """Why nobody can tell what is in the ring, where that is not found (`pairing.ring_unknown`).
    What is there was neither delivered nor deleted, and `recordings` does not have it."""
    came_back: tuple[deletions.Held, ...] = ()
    """What was removed here because the person had had it deleted before, and it had turned up
    again (`deletions.remove_what_came_back`)."""


def leave(dirs: paths.Dirs, delete_recordings: bool = False,
          deliver: Callable[[paths.Dirs], bool] | None = None, keep_ring: bool = False,
          keep_list: bool = False, before_it_ends: Callable[[], None] | None = None) -> Left:
    """End the pairing of this computer, and say what became of it.

    What the ring holds is delivered first, unless `delete_recordings` says that it is deleted
    instead. What the server has by then leaves the ring, and what it does not have is the
    person's to keep or to delete. A computer that is not paired has nothing to end, and its ring
    is treated in the same way. A recording that a deletion has still to remove is neither
    delivered nor counted as left (`deletions.covered`), under this pairing or a later one. One that
    has turned up again after its deletion was finished here is removed.

    `deliver` makes that delivery in the place of `deliver_the_last` and returns what that does.
    It is for a caller that has something to say first, and is called only where something waits
    to be delivered.

    What the log of the windows still holds is deleted, because no server gets it any more and
    nobody else reads it (`run.drop_windows`).

    With `keep_ring` the ring is left as it is, with what the server has of it. Nothing of it is
    delivered, removed or looked at, and `Left.recordings` is empty. That is for a caller that has
    delivered by itself, and for one that does not know where the ring is.

    With `keep_list` the list of the deletions is neither read nor changed: the server is asked for
    none of them, and `Left.deletions` is empty. That is for a caller that has found that the list
    cannot be used. Without it such a list keeps the computer paired.

    `before_it_ends` is called before the server is told and the pairing goes. What a caller writes
    down there holds whatever ends this process afterward. An `OSError` of it keeps the computer
    paired, on both sides.

    Leaving does not depend on the server. One that is away, or that refuses, costs its part of
    the answer and raises nothing.
    """
    known = pairing.load(dirs)
    deliver = deliver_the_last if deliver is None else deliver
    paused = (known is not None and not (delete_recordings or keep_ring)
              and bool(run.unsent(dirs)) and deliver(dirs))
    try:
        back = () if keep_ring else tuple(deletions.remove_what_came_back(dirs))
        # The server is asked and told while this computer still has the token to do it with.
        # The pairing is forgotten here whatever the answers are.
        undeleted = [] if keep_list else deletions.ask_before_leaving(dirs, known)
        if before_it_ends is not None:
            before_it_ends()
        server = None if known is None else Api.leave(
            known.server, known.token, own=proof.of_pairing(dirs, known.client))
        # Why recordings may stay behind is noted of this pairing, and is read before it goes.
        still = None if known is None else run.standstill(dirs, known)
        pairing.clear(dirs)
        reader_run.forget(dirs)
    finally:
        if paused:
            files.remove(pairing.paused_flag(dirs))
    undeleted = deletions.give_up(dirs, undeleted)
    if keep_ring:
        return Left(known, server, undeleted, [], still, paused)
    # Asked here: a volume that has come back meanwhile is looked into by what follows.
    unknown = pairing.ring_unknown(dirs)
    run.drop_delivered(dirs)
    run.drop_windows(dirs, None)
    if delete_recordings:
        root = pairing.ring_dir(dirs)
        for segment in ring.list_segments(root):
            try:
                files.remove(root / segment.name)
            except OSError:
                pass   # still being written; it is counted below as left
    return Left(known, server, undeleted, run.unsent(dirs), still, paused, unknown, back)


def deliver_the_last(dirs: paths.Dirs, clock=time) -> bool:
    """Have what the ring holds delivered while this computer is still paired. Once the
    pairing has ended nothing delivers it: the next pairing sets it aside.

    A recorder that runs has its newest files open. It is made to close them as `jobos
    client pause` makes it, and its own upload loop delivers them. That is waited for. The
    loop may be in a wait of its own, which lasts for minutes after failures. So it is asked
    for a pass at once, which sends what is finished, and for another when the recorder has
    closed its files, some seconds later.
    Where no recorder runs, one pass over the ring is made here, as after a recorder's end.
    Either takes `LEAVE_SECONDS` at most. What is not delivered by then stays in the ring.

    Returns whether recording was paused here. The caller ends that pause once the pairing
    has ended, so that the recorder does not record for it again in between. A pause that
    the person made is left as it is.

    `clock` is the `time` module, or anything else with its `monotonic` and `sleep`.
    """
    try:
        recorder = autostart.runs("client")
    except OSError:
        recorder = False
    if not recorder:
        try:
            run.deliver_the_rest(dirs, budget_seconds=LEAVE_SECONDS)
        except (Unreachable, Refused, OSError):
            pass
        return False
    flag = pairing.paused_flag(dirs)
    # A pause that ends before the delivery can be over counts as none. The recorder would record
    # again meanwhile, and what it has open is not delivered.
    pairing.let_go(flag, time.time() + LEAVE_SECONDS)
    paused_here = not flag.exists()
    flag.touch()
    try:
        run.ask_for_a_pass(dirs)
        closed = False
        deadline = clock.monotonic() + LEAVE_SECONDS
        while run.unsent(dirs) and clock.monotonic() < deadline:
            if not closed and run.closed_for_a_pause(dirs):
                closed = True
                run.ask_for_a_pass(dirs)
            clock.sleep(0.5)
    except BaseException:
        if paused_here:
            files.remove(flag)
        raise
    return paused_here
