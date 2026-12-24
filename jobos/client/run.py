"""The uploader as a running thing: pass after pass, reports in between, patience on failure."""

from __future__ import annotations

import logging
import threading
import time

import jobos
from jobos import files, paths, ring
from jobos.client import pairing
from jobos.client.api import Api, Refused, Unreachable, system_name
from jobos.client.uploader import Pass, Uploader

INTERVAL = 15.0
"""Seconds between passes over the ring when there is nothing left to send."""

REPORT_EVERY = 60.0
"""Seconds between status reports to the server."""

PASS_BUDGET = 60.0
"""Seconds one pass may spend sending before the loop looks at its other duties."""

LAST_PASS_BUDGET = 20.0
"""Seconds the pass after the recorder's end may spend sending. What it leaves goes with the
next start."""

_WAITS = (15.0, 30.0, 60.0, 120.0, 300.0)
"""How long to wait after the first, second, ... failure in a row to reach the server."""

log = logging.getLogger("jobos.client")


def uploaded_file(dirs: paths.Dirs):
    return dirs.state / "uploaded.json"


def report(dirs: paths.Dirs, last: Pass | None = None) -> dict:
    """What this computer tells its server about itself."""
    segments = ring.list_segments(pairing.ring_dir(dirs))
    return {
        "client": {"version": jobos.__version__, "system": system_name()},
        "paused": pairing.paused_flag(dirs).exists(),
        "ring": {
            "segments": len(segments),
            "bytes": sum(segment.size for segment in segments),
            "oldest": segments[0].start if segments else None,
            "newest": segments[-1].start if segments else None,
        },
        "waiting": last.waiting if last is not None else None,
        "recorder": files.read_json(pairing.ring_dir(dirs) / "status.json"),
    }


def deliver_the_rest(dirs: paths.Dirs, budget_seconds: float = LAST_PASS_BUDGET) -> Pass | None:
    """One pass for a recorder that has ended, which also sends the files it wrote last.

    While a recorder runs, the newest file of each track is open, and a pass leaves it alone
    until it has been still for a while. A recorder that has ended has closed its files, so
    there is nothing to wait for. None when this computer is not paired. Raises what a pass
    raises; the files stay in the ring then.
    """
    current = pairing.load(dirs)
    if current is None:
        return None
    api = Api(current.server, current.token)
    try:
        uploader = Uploader(api, pairing.ring_dir(dirs), uploaded_file(dirs))
        return uploader.run_once(budget_seconds=budget_seconds, quiet=0.0)
    finally:
        api.close()


def upload_until(stop: threading.Event, dirs: paths.Dirs, interval: float = INTERVAL,
                 report_every: float = REPORT_EVERY) -> None:
    """Keep the ring delivered until `stop` is set.

    A computer that is not paired waits and looks again, so that pairing it needs no restart.
    When the server says the pairing was ended, the computer forgets the server, which also
    stops the recorder. A pass that fails, because the server is away or a file of this
    computer cannot be read or written, is tried again later; nothing ends the loop but `stop`.
    """
    loop = _Loop(dirs, interval, report_every)
    try:
        while not stop.is_set():
            try:
                wait = loop.step()
                loop.failures = 0
            except Unreachable as unreachable:
                wait = loop.failed()
                if loop.failures == 1:
                    log.warning("%s; segments stay in the ring until it does", unreachable)
            except Refused as refused:
                wait = loop.failed()
                log.warning("the server refused: %s; trying again in %d s", refused, wait)
            except OSError as error:
                # The disk is full, or another program holds a file this pass needs.
                wait = loop.failed()
                log.warning("a pass over the ring failed: %s; trying again in %d s", error, wait)
            stop.wait(wait)
    finally:
        loop.close()


class _Loop:
    """What the loop carries from one pass to the next."""

    def __init__(self, dirs: paths.Dirs, interval: float, report_every: float):
        self.dirs, self.interval, self.report_every = dirs, interval, report_every
        self.api: Api | None = None
        self.known: pairing.Pairing | None = None
        self.failures = 0
        self.reported = float("-inf")
        self.last: Pass | None = None

    def step(self) -> float:
        """One pass. Returns the seconds to wait before the next."""
        dirs = self.dirs
        current = pairing.load(dirs)
        if current != self.known:
            self.close()
            self.api = Api(current.server, current.token) if current else None
            self.known, self.reported, self.last = current, float("-inf"), None
        if self.api is None:
            return self.interval
        try:
            uploader = Uploader(self.api, pairing.ring_dir(dirs), uploaded_file(dirs))
            self.last = uploader.run_once(budget_seconds=PASS_BUDGET)
            if self.last.sent:
                log.info("sent %d segments, %d bytes; %d waiting", len(self.last.sent),
                         self.last.sent_bytes, self.last.waiting)
            if time.monotonic() - self.reported >= self.report_every:
                self.api.status(report(dirs, self.last))
                self.reported = time.monotonic()
        except Refused as refused:
            if refused.error != "revoked":
                raise
            log.warning("the server ended this computer's pairing; recording stops")
            pairing.clear(dirs)
            return 0.0
        return 0.0 if self.last.waiting else self.interval

    def failed(self) -> float:
        """Count a failed pass. Returns how long to wait after it."""
        self.failures += 1
        return _WAITS[min(self.failures, len(_WAITS)) - 1]

    def close(self) -> None:
        if self.api is not None:
            self.api.close()
            self.api = None
