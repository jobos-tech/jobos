"""`jobos server meetings`, `transcript` and `transcribe`: the meetings of a job, what was
said in them and which of them the job's notes hold a record of, read from the server's
records. And what installed packages can add to the server: `jobos server engines`, the
engines of speech recognition that transcripts can be made with, and `jobos server passes`,
the passes over the recordings.

Like the other managing commands they work on the records directly and do not need the
server to be running. Finding meetings and making transcripts is the running server's work;
these show what it found and tell it what to make again.

A meeting is found while it goes on, and its words are there some minutes after they were said.
What is printed for a person has such a meeting, and says that it goes `so far` and up to when its
words are there. A script that takes the JSON is given it with `--open` alone: one that does not
know of such meetings would take what there is of one for the whole.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
from collections.abc import Callable
from pathlib import Path

from jobos import autostart, paths
from jobos.server import (clock, engines, hearing, meetings, passes, run, transcribe,
                          which_job)
from jobos.server.store import Store, StoreError


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the commands to `jobos server`. `guarded` turns what the records refuse into one
    line on the terminal, as it does for the other commands."""
    found = actions.add_parser("meetings", help="list the meetings found in a job's recordings")
    which_job.may_be_left_out(found)
    found.add_argument("--days", type=int, metavar="N",
                       help="only the meetings that began in the last N days")
    found.add_argument("--json", action="store_true")
    found.add_argument("--open", action="store_true",
                       help="with --json: also the meetings that may still be going on")
    found.set_defaults(run=guarded(_meetings))

    said = actions.add_parser("transcript", help="print what was said in a meeting")
    said.add_argument("job")
    said.add_argument("meeting", help="its identifier, as `jobos server meetings` shows it, or "
                                      "`last` for the newest")
    said.add_argument("--json", action="store_true")
    said.add_argument("--open", action="store_true",
                      help="with --json: the words that are there, also while more are to come")
    said.set_defaults(run=guarded(_transcript))
    said.mistaken = _without_a_meeting(", and `last` in its place is the newest")

    again = actions.add_parser("transcribe", help="have the transcript of a meeting made again")
    again.add_argument("job")
    again.add_argument("meeting", help="its identifier, as `jobos server meetings` shows it")
    again.set_defaults(run=guarded(_transcribe))
    again.mistaken = _without_a_meeting("")

    listing = actions.add_parser("engines", help="list the engines of speech recognition, "
                                                 "built in and from installed packages")
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(run=guarded(_engines))

    added = actions.add_parser("passes", help="list the passes that installed packages add to "
                                              "the server")
    added.add_argument("--json", action="store_true")
    added.set_defaults(run=guarded(_passes))


def _without_a_meeting(more: str) -> Callable[[list[str]], str | None]:
    """What a command for one meeting says to somebody who typed the job alone."""
    def says(typed: list[str]) -> str | None:
        words = [word for word in typed if not word.startswith("-")]
        job = which_job.found(words[0]) if len(words) == 1 else None
        return job and f"the meeting is missing: {_listed(job)}{more}"
    return says


def _listed(job: str) -> str:
    return f"`jobos server meetings {job}` lists its meetings"


def _one(store: Store, job: str, identifier: str) -> dict:
    try:
        return store.meeting(job, identifier)
    except StoreError as error:
        raise ValueError(f"{error}: {_listed(job)}") from None


def _newest(store: Store, job: str, open: bool) -> dict:
    """The meeting that stands last in the list. One that may still be going on counts with `open`
    alone, as it is listed."""
    if those := store.meetings(job, open=open):
        return those[-1]
    raise ValueError(f"no meetings are found for {job} yet")


def _meetings(args: argparse.Namespace) -> int:
    if args.days is not None and args.days < 1:
        raise ValueError("--days is a whole number of days, 1 or more")
    since = None if args.days is None else int(time.time()) - args.days * 24 * 3600
    dirs = paths.prepare(paths.dirs())
    store = Store(run.store_path(dirs))
    try:
        found = meetings.listed(store, args.job, since, settings=run.command_settings(dirs),
                                open=args.open or not args.json)
        by = clock.of(store, args.job)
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
                  f"about once a minute: {autostart.start_with('server')}")
        return 0
    for meeting in found:
        print(f"{meeting['id']}  {by.span(meeting['began'], meeting['until'], '%H:%M')}"
              f"{' so far' if meeting['so_far'] else ''}  {meeting['minutes']:4} min"
              f"  {names.get(meeting['client'], meeting['client']):20}"
              f"  {_standing(args.job, meeting, by)}{_record(meeting)}")
    if said := by.said():
        print(said)
    return 0


def _standing(job: str, meeting: dict, by: clock.Clock) -> str:
    """Where a meeting's transcript stands, in words. While more of its words can come, because a
    recording of it waits or because it may still be going on, that is up to when they are there.
    Of a meeting that is over it is then said what the others wait for. The search in what was said
    names this list for that (`text_cli._say_meetings`)."""
    stands, reason = meeting["transcript"], meeting["reason"]
    waits = stands in ("waiting", "running", "unavailable")
    said = {"ready": "transcript ready", "waiting": "waiting for its transcript",
            "running": "its transcript is being made", "unavailable": "no transcript"}.get(stands)
    if meeting["said_until"] is not None and (waits or stands == "ready" and meeting["so_far"]):
        said = f"words up to {by.written(meetings.nearest(meeting['said_until']), '%H:%M')}"
        if not meeting["so_far"]:
            said += ", and some are not there yet"
            how = "is being" if stands == "running" else "waits to be"
            reason = reason or f"more of its sound {how} made into words"
    if said is None:
        said = _without(job, meeting)
    elif reason:
        said += f": {reason}"
    if meeting["long"]:
        said += f" (longer than {meetings.LONG // 60} minutes: it may be more than one meeting)"
    return said


def _record(meeting: dict) -> str:
    """What follows where a meeting's transcript stands: the note that is the record of the
    meeting, which `jobos server note show` prints, and nothing where the job's notes hold
    none. A record names what it was written from, and one that names something else than the
    meeting has now is said to be of the meeting as it was. One that the person removed is told
    of too, so that nobody takes it for one that is to come."""
    if meeting["record"] == "none":
        return ""
    if meeting["record"] == "removed":
        return "  record removed"
    said = f"  record {meeting['note']}"
    if meeting["record"] == "older":
        said += ", written before the meeting's words changed"
    return said


def _without(job: str, meeting: dict) -> str:
    """That a meeting has no transcript, why, and how to have one made. This is said of one that
    could not be made, and of a state that this JobOS does not know: a later one can have written
    it into the records."""
    why = f": {meeting['reason']}" if meeting["reason"] else "."
    return f"no transcript{why} {_again(job, meeting)}"


def _again(job: str, meeting: dict) -> str:
    return f"Try again with: jobos server transcribe {job} {meeting['id']}"


def _transcript(args: argparse.Namespace) -> int:
    dirs = paths.prepare(paths.dirs())
    missing = engines.choose(run.command_settings(dirs))[1]
    open = args.open or not args.json
    store = Store(run.store_path(dirs))
    try:
        store.job(args.job)
        by = clock.of(store, args.job)
        recorded = (_newest(store, args.job, open) if args.meeting == "last" else
                    _one(store, args.job, args.meeting))
        meeting, document, lacks = _said_in(store, dirs.data, recorded, missing, open)
        if document is None and not open and _said_in(store, dirs.data, recorded, missing, True)[1]:
            lacks = ("has no whole transcript yet. The words that are there so far: jobos server "
                     f"transcript {args.job} {meeting['id']} --json --open")
    finally:
        store.close()
    if document is None:
        raise ValueError(f"the meeting {meeting['id']} {lacks}")
    if args.json:
        print(json.dumps(document, indent=2))
        return 0
    said, last = _lines(document, by), _until(meeting, document, by)
    whose = by.said() if said or last else ""       # else there is no time to say it of
    if not document["turns"]:
        said.append(transcribe.NO_WORDS_YET if last else transcribe.NOTHING)
    print("\n".join([*said, *filter(None, [whose, last])]))
    return 0


def _said_in(store: Store, root: Path, recorded: dict, missing: str | None,
             open: bool) -> tuple[dict, dict | None, str]:
    """A meeting of the records as it is given, its transcript, and nothing; or the meeting, None,
    and why there is no transcript to give. With `open` a transcript has the words that are there,
    whatever is to come, and says how far they go."""
    document = transcribe.published(store, root, recorded, open, missing)
    meeting, until = meetings.given(store, recorded, missing, open), None
    if document is not None:
        document = {**document, "meeting": {
            **document.get("meeting", {}),
            **{key: meeting[key] for key in ("start", "end", "began", "ended")}}}
    if document is not None and open:
        # One that was made of the meeting as a whole does not name a moment.
        until = document.get("said_until", meeting["end"])
        document |= {"so_far": meeting["so_far"], "said_until": until}
    job = recorded["job"]
    # The system is asked which command starts the server, so only where it is named.
    start = autostart.start_with("server") if meeting["transcript"] == "waiting" else ""
    lacks = {
        "ready": f"has lost its transcript. {_again(job, meeting)}",
        "waiting": ("waits for its transcript"
                    + (f": {meeting['reason']}" if meeting["reason"] else
                       f", which the running server makes: {start}")),
        "running": "has no transcript yet: it is being made",
        "unavailable": f"has no transcript: {meeting['reason']}",
    }.get(meeting["transcript"])
    if document is None or lacks is None or open and until is None:
        return meeting, None, lacks or f"has {_without(job, meeting)}"
    return meeting, document, ""


def _lines(document: dict, by: clock.Clock) -> list[str]:
    """The lines of a transcript. That of a recording which is still to be heard says so, where
    `transcribe.lines` says of every one without words that it could not be made into some."""
    said = transcribe.lines(document, by)
    for hole in document.get("missing") or ():
        if hole["reason"] == hearing.BEING_MADE:
            [line] = transcribe.lines({"turns": [], "missing": [hole]}, by)
            said[said.index(line)] = (f"{line.partition(': ')[0]}: this stretch is "
                                      f"{hearing.BEING_MADE}")
    return said


def _until(meeting: dict, document: dict, by: clock.Clock) -> str:
    """How far the words of a meeting go, of which more can come, and nothing where all of them are
    there. Whether a meeting goes on is known to nobody, so no more is said than that it may."""
    upto = by.written(meetings.nearest(document["said_until"]), "%H:%M")
    words, sound, later = f"These are its words up to {upto}", "its sound", ""
    if not document["turns"]:
        words, sound = f"Its sound was listened to up to {upto}", "it"
        later = ", and later words come some minutes after they were said"
    if meeting["so_far"]:
        return f"The meeting may still be going on. {words}{later}."
    if meeting["transcript"] != "ready":
        return f"{words}, and more of {sound} waits to be made into words."
    return ""


def _transcribe(args: argparse.Namespace) -> int:
    dirs = paths.prepare(paths.dirs())
    store = Store(run.store_path(dirs))
    try:
        store.job(args.job)
        _one(store, args.job, args.meeting)
        missing = engines.choose(run.command_settings(dirs))[1]
        if missing:
            raise ValueError(missing)
        store.heard.anew(args.job, args.meeting)
    finally:
        store.close()
    if (dirs.state / "server.json").exists():
        print(f"The transcript of {args.meeting} will be made again. Where it stands: "
              f"jobos server meetings {args.job}")
    else:
        print(f"The transcript of {args.meeting} will be made again when the server runs: "
              f"{autostart.start_with('server')}")
    return 0


def _engines(args: argparse.Namespace) -> int:
    """List every registered engine on a line of its own: its name, where it comes from,
    `chosen` on the one that the settings name, and what that one is missing or why a name
    is not used. Only the settings file is read, and nothing is written. Where what a package
    registers could not be read, the others are listed and the command fails."""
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
        # The list may be short of an engine.
        print(f"jobos: {unread}", file=sys.stderr)
        return 1
    return 0


def _passes(args: argparse.Namespace) -> int:
    """List every registered pass on a line of its own: its name, the package that registers
    it, `chosen` where the settings name it, and why a name is not used. Under them stands a
    sentence for each name in the settings that nothing registers. Only the settings file is
    read, nothing is written, and no pass is loaded. Where what a package registers could not
    be read, the others are listed and the command fails."""
    found, unread = passes.listed(run.command_settings(paths.dirs()))
    if args.json:
        print(json.dumps(found, indent=2))
    else:
        there = [line for line in found if line["source"]]
        if there:
            _names(there)
        elif unread is None:
            print("No installed package registers a pass.")
        for line in found:
            if not line["source"]:
                print(line["says"])
    if unread:
        print(f"jobos: {unread}", file=sys.stderr)
        return 1
    return 0


def _names(found: list[dict]) -> None:
    """Print the names that `engines.listed` or `passes.listed` gave, in columns. What is said of
    one in several lines, with a line to copy among them (`engines.with_line`), follows below."""
    wide = {column: max(len(line[column]) for line in found) for column in ("name", "source")}
    below = [line["says"] for line in found if "\n" in (line["says"] or "")]
    for line in found:
        says = "" if line["says"] in below else line["says"] or ""
        print(f"{line['name']:{wide['name']}}   {line['source']:{wide['source']}}   "
              f"{'chosen' if line['chosen'] else '':6}   {says}".rstrip())
    for says in below:
        print(f"\n{says}")
