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


def upload_until(stop: threading.Event, dirs: paths.Dirs, interval: float = INTERVAL,
                 report_every: float = REPORT_EVERY) -> None:
    """Keep the ring delivered until `stop` is set.

    A computer that is not paired waits and looks again, so that pairing it needs no restart.
    When the server says the pairing was ended, the computer forgets the server, which also
    stops the recorder.
    """
    api: Api | None = None
    known: pairing.Pairing | None = None
    failures = 0
    reported = float("-inf")
    last: Pass | None = None
    try:
        while not stop.is_set():
            current = pairing.load(dirs)
            if current != known:
                if api is not None:
                    api.close()
                api = Api(current.server, current.token) if current else None
                known, failures, reported, last = current, 0, float("-inf"), None
            if api is None:
                stop.wait(interval)
                continue

            wait = interval
            try:
                uploader = Uploader(api, pairing.ring_dir(dirs), uploaded_file(dirs))
                last = uploader.run_once(budget_seconds=PASS_BUDGET)
                if last.sent:
                    log.info("sent %d segments, %d bytes; %d waiting", len(last.sent),
                             last.sent_bytes, last.waiting)
                if time.monotonic() - reported >= report_every:
                    api.status(report(dirs, last))
                    reported = time.monotonic()
                failures = 0
                if last.waiting:
                    wait = 0.0
            except Refused as refused:
                if refused.error == "revoked":
                    log.warning("the server ended this computer's pairing; recording stops")
                    pairing.clear(dirs)
                    continue
                failures += 1
                wait = _WAITS[min(failures, len(_WAITS)) - 1]
                log.warning("the server refused: %s; trying again in %d s", refused, wait)
            except Unreachable as unreachable:
                failures += 1
                wait = _WAITS[min(failures, len(_WAITS)) - 1]
                if failures == 1:
                    log.warning("%s; segments stay in the ring until it does", unreachable)
            stop.wait(wait)
    finally:
        if api is not None:
            api.close()
