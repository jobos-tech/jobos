"""`jobos server meetings`, `transcript` and `transcribe`: the meetings of a job and what was
said in them, read from the server's records.

Like the other managing commands they work on the records directly and do not need the
server to be running. Finding meetings and making transcripts is the running server's work;
these show what it found and tell it what to make again.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import datetime

from jobos import paths
from jobos.server import engines, meetings, run, transcribe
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

    said = actions.add_parser("transcript", help="print what was said in a meeting")
    said.add_argument("job")
    said.add_argument("meeting", help="its identifier, as `jobos server meetings` shows it")
    said.add_argument("--json", action="store_true")
    said.set_defaults(run=guarded(_transcript))

    again = actions.add_parser("transcribe", help="have the transcript of a meeting made again")
    again.add_argument("job")
    again.add_argument("meeting", help="its identifier, as `jobos server meetings` shows it")
    again.set_defaults(run=guarded(_transcribe))


def _meetings(args: argparse.Namespace) -> int:
    if args.days is not None and args.days < 1:
        raise ValueError("--days is a whole number of days, 1 or more")
    since = None if args.days is None else int(time.time()) - args.days * 24 * 3600
    dirs = paths.prepare(paths.dirs())
    store = Store(run.store_path(dirs))
    try:
        found = meetings.listed(store, args.job, since, settings=run.settings(dirs))
        names = {client.id: client.name for client in store.clients()}
        unmeasured = bool(store.unmeasured(1, args.job))
    except meetings.MeetingsError as error:
        raise ValueError(str(error)) from None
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
            "running": "its transcript is being made",
            "unavailable": f"no transcript: {meeting['reason']}"}.get(meeting["transcript"])
    if said is None:
        said = f"no transcript: {meeting['reason']} {_again(job, meeting)}"
    if meeting["long"]:
        said += f" (longer than {meetings.LONG // 60} minutes: it may be more than one meeting)"
    return said


def _again(job: str, meeting: dict) -> str:
    return f"Try again with: jobos server transcribe {job} {meeting['id']}"


def _transcript(args: argparse.Namespace) -> int:
    dirs = paths.prepare(paths.dirs())
    store = Store(run.store_path(dirs))
    try:
        store.job(args.job)
        recorded = store.meeting(args.job, args.meeting)
    finally:
        store.close()
    meeting = meetings.shown(recorded, engines.choose(run.settings(dirs))[1])
    document = transcribe.published(dirs.data, recorded)
    if document is None:
        lacks = {
            "ready": f"has lost its transcript. {_again(args.job, meeting)}",
            "waiting": "waits for its transcript, which the running server makes: "
                       "jobos server run",
            "running": "has no transcript yet: it is being made",
            "unavailable": f"has no transcript: {meeting['reason']}",
            "failed": f"has no transcript: {meeting['reason']} {_again(args.job, meeting)}",
        }[meeting["transcript"]]
        raise ValueError(f"the meeting {meeting['id']} {lacks}")
    if args.json:
        print(json.dumps(document, indent=2))
    else:
        print("\n".join(transcribe.lines(document)
                        or ["Nothing was said that the recognizer made out."]))
    return 0


def _transcribe(args: argparse.Namespace) -> int:
    dirs = paths.prepare(paths.dirs())
    store = Store(run.store_path(dirs))
    try:
        store.job(args.job)
        store.meeting(args.job, args.meeting)
        missing = engines.choose(run.settings(dirs))[1]
        if missing:
            raise ValueError(missing)
        store.mark_meeting(args.job, args.meeting, "waiting")
    finally:
        store.close()
    if (dirs.state / "server.json").exists():
        print(f"The transcript of {args.meeting} will be made again. Where it stands: "
              f"jobos server meetings {args.job}")
    else:
        print(f"The transcript of {args.meeting} will be made again when the server runs: "
              "jobos server run")
    return 0


def _local(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds).astimezone()
