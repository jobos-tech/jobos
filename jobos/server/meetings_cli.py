"""`jobos server meetings`, `transcript` and `transcribe`: the meetings of a job, what was
said in them and which of them the job's notes hold a record of, read from the server's
records. And what installed packages can add to the server: `jobos server engines`, the
engines of speech recognition that transcripts can be made with, and `jobos server passes`,
the passes over the recordings.

Like the other managing commands they work on the records directly and do not need the
server to be running. Finding meetings and making transcripts is the running server's work;
these show what it found and tell it what to make again.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from datetime import datetime

from jobos import paths
from jobos.server import engines, meetings, passes, run, transcribe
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

    listing = actions.add_parser("engines", help="list the engines of speech recognition, "
                                                 "built in and from installed packages")
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(run=guarded(_engines))

    added = actions.add_parser("passes", help="list the passes that installed packages add to "
                                              "the server")
    added.add_argument("--json", action="store_true")
    added.set_defaults(run=guarded(_passes))


def _meetings(args: argparse.Namespace) -> int:
    if args.days is not None and args.days < 1:
        raise ValueError("--days is a whole number of days, 1 or more")
    since = None if args.days is None else int(time.time()) - args.days * 24 * 3600
    dirs = paths.prepare(paths.dirs())
    store = Store(run.store_path(dirs))
    try:
        found = meetings.listed(store, args.job, since,
                                settings=run.command_settings(dirs))
        # Each with what the job's notes hold of it, as the owner's address gives it.
        found = store.notes.marked(args.job, found)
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
              f"  {_standing(args.job, meeting)}{_record(meeting)}")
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


def _record(meeting: dict) -> str:
    """What follows where a meeting's transcript stands: the note that is the record of the
    meeting, which `jobos server note show` prints, and nothing where the job's notes hold
    none. A record names the sound it was written from, and one that names other sound than
    the meeting is made of now is said to be of the meeting as it was."""
    if meeting["record"] == "none":
        return ""
    said = f"  record {meeting['note']}"
    if meeting["record"] == "older":
        said += ", written before the meeting's sound changed"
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
    meeting = meetings.shown(recorded, engines.choose(run.command_settings(dirs))[1])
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
        missing = engines.choose(run.command_settings(dirs))[1]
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


def _engines(args: argparse.Namespace) -> int:
    """List every registered engine on a line of its own: its name, where it comes from,
    `chosen` on the one that the settings name, and what that one is missing or why a name
    is not used. Only the settings file is read, and nothing is written. Where the engines
    of packages could not be read, the built-in ones are listed and the command fails."""
    settings = run.command_settings(paths.dirs())
    found = engines.listed(settings)
    if args.json:
        print(json.dumps(found, indent=2))
    else:
        _names(found)
        if not any(line["chosen"] for line in found):
            # Recognition is turned off, or the settings name what is not registered.
            print(engines.choose(settings)[1])
    unread = engines.unread()
    if unread:
        # The list is short of every engine that a package registers.
        print(f"jobos: {unread}", file=sys.stderr)
        return 1
    return 0


def _passes(args: argparse.Namespace) -> int:
    """List every registered pass on a line of its own: its name, the package that registers
    it, `chosen` where the settings name it, and why a name is not used. Under them stands a
    sentence for each name in the settings that nothing registers. Only the settings file is
    read, nothing is written, and no pass is loaded. Where the passes of packages could not
    be read, that is said and the command fails."""
    found, unread = passes.listed(run.command_settings(paths.dirs()))
    if args.json:
        print(json.dumps(found, indent=2))
    elif unread is None:
        there = [line for line in found if line["source"]]
        if there:
            _names(there)
        else:
            print("No installed package registers a pass.")
        for line in found:
            if not line["source"]:
                print(line["says"])
    if unread:
        print(f"jobos: {unread}", file=sys.stderr)
        return 1
    return 0


def _names(found: list[dict]) -> None:
    """Print the names that `engines.listed` or `passes.listed` gave, in columns."""
    wide = {column: max(len(line[column]) for line in found) for column in ("name", "source")}
    for line in found:
        print(f"{line['name']:{wide['name']}}   {line['source']:{wide['source']}}   "
              f"{'chosen' if line['chosen'] else '':6}   {line['says'] or ''}".rstrip())


def _local(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds).astimezone()
