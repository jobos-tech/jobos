"""`jobos server meetings`: the meetings of a job, read from the server's records.

Like the other managing commands it works on the records directly and does not need the
server to be running. Finding meetings is the running server's work; this only shows what it
found.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime

from jobos import paths
from jobos.server import meetings, run
from jobos.server.store import Store


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the commands to `jobos server`. `guarded` turns what the records refuse into one
    line on the terminal, as it does for the other commands."""
    found = actions.add_parser("meetings", help="list the meetings found in a job's recordings")
    found.add_argument("job")
    found.add_argument("--days", type=int, metavar="N",
                       help="only the meetings that began in the last N days")
    found.add_argument("--json", action="store_true")
    found.set_defaults(run=guarded(_meetings))


def _meetings(args: argparse.Namespace) -> int:
    if args.days is not None and args.days < 1:
        raise ValueError("--days is a whole number of days, 1 or more")
    since = None if args.days is None else int(time.time()) - args.days * 24 * 3600
    store = Store(run.store_path(paths.prepare(paths.dirs())))
    try:
        found = meetings.listed(store, args.job, since)
        names = {client.id: client.name for client in store.clients()}
        unmeasured = bool(store.unmeasured(1, args.job))
    finally:
        store.close()
    if args.json:
        print(json.dumps(found, indent=2))
        return 0
    if not found:
        print(f"No meetings are found for {args.job} yet.")
        if unmeasured:
            print("Some of its sound has not been looked at. The running server does that "
                  "about once a minute: jobos server run")
        return 0
    for meeting in found:
        start, end = _local(meeting["start"]), _local(meeting["end"])
        until = "%H:%M" if start.date() == end.date() else "%Y-%m-%d %H:%M"
        minutes = (meeting["end"] - meeting["start"]) // 60
        print(f"{meeting['id']}  {start:%Y-%m-%d %H:%M} to {end.strftime(until)}"
              f"  {minutes:4} min  {names.get(meeting['client'], meeting['client']):20}"
              f"  {_standing(args.job, meeting)}")
    return 0


def _standing(job: str, meeting: dict) -> str:
    """Where a meeting's transcript stands, in words."""
    said = {"ready": "transcript ready", "waiting": "waiting for its transcript",
            "running": "its transcript is being made"}.get(meeting["transcript"])
    if said is None:
        said = (f"no transcript: {meeting['reason']} Try again with: "
                f"jobos server transcribe {job} {meeting['id']}")
    if meeting["long"]:
        said += f" (longer than {meetings.LONG // 60} minutes: it may be more than one meeting)"
    return said


def _local(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds).astimezone()
