"""`jobos client ...`: what the person does on a computer that is recorded."""

from __future__ import annotations

import argparse
import contextlib
import json
import logging
import math
import os
import re
import secrets
import shlex
import signal
import sys
import threading
import time
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, timedelta
from pathlib import Path

from jobos import (about, autostart, files, logfile, newer, own_ffmpeg, own_files, paths, proof,
                   ring)
from jobos.client import (deletions, describe, dialog, icon, leave_out_cli, leaving, pairing,
                          plasma, run, screens_cli)
from jobos.client.api import (NOT_KNOWN, NOT_TOLD, TOLD, Api, Refused, Stranger, Unreachable,
                              computer_name)
from jobos.client.leaving import LEAVE_SECONDS
from jobos.client.reader import cli as reader_cli
from jobos.client.reader import run as reader_run
from jobos.client.recorder import macos_build


def add_parser(commands: argparse._SubParsersAction) -> None:
    client = commands.add_parser("client", help="this computer as a recorded computer")
    actions = client.add_subparsers(dest="action", metavar="ACTION", required=True)

    join = actions.add_parser("join", help="pair this computer with a server")
    join.add_argument("server", help="the server's address, as `jobos server invite` printed it")
    join.add_argument("code", help="the pairing code")
    join.add_argument("--name", help="the name to show for this computer (default: its own)")
    join.set_defaults(run=_join)

    leave = actions.add_parser("leave", help="end the pairing; recording stops")
    leave.add_argument("--delete-recordings", action="store_true",
                       help="also delete the recordings that were not sent yet")
    leave.set_defaults(run=_leave)

    delete = actions.add_parser(
        "delete", help="delete what this computer recorded in a stretch of time",
        description="Delete what this computer recorded in a stretch of time, here and on its "
                    "server. It shows what goes and asks first.")
    stretch = delete.add_mutually_exclusive_group(required=True)
    stretch.add_argument("--last", metavar="DURATION",
                         help="the stretch from this long ago to now, such as 15m, 90s or 2h")
    stretch.add_argument("--from", dest="begin", metavar="MOMENT",
                         help="the stretch from this moment on, such as 2026-03-14T10:17:30, or "
                              "10:17 for one of today")
    stretch.add_argument("--day", help="a day such as 2026-03-14, today or yesterday; of today, "
                                       "what was recorded so far")
    delete.add_argument("--to", dest="end", metavar="MOMENT",
                        help="with --from: where the stretch ends (default: now)")
    delete.add_argument("--yes", action="store_true", help="delete without asking")
    delete.set_defaults(run=_delete, refuse=delete.error)
    delete.mistaken = _without("--last", delete)

    status = actions.add_parser("status", help="show the pairing and what waits to be sent")
    status.add_argument("--json", action="store_true")
    status.set_defaults(run=_status)

    pause = actions.add_parser(
        "pause", help="stop recording for a time, or until `jobos client resume`")
    pause.add_argument("--for", dest="duration", metavar="DURATION",
                       help="record again by itself after this long, such as 30m, 90s or 2h "
                            "(default: not before `jobos client resume`)")
    pause.set_defaults(run=_pause)
    pause.mistaken = _without("--for", pause)
    resume = actions.add_parser("resume", help="allow recording again")
    resume.set_defaults(run=_resume)

    record = actions.add_parser("run", help="record this computer and send the recordings")
    record.set_defaults(run=_run)
    stop = actions.add_parser("stop", help="end the recorder that runs on this computer")
    stop.set_defaults(run=_stop)
    autostart.add_parser(actions, "client")
    icon.add_parser(actions)

    allow = actions.add_parser(
        "allow", help="let the recorder see the screen, where the system has to be asked")
    allow.set_defaults(run=_allow_command)
    check = actions.add_parser("check", help="see whether this computer has what the recorder "
                                             "needs")
    check.set_defaults(run=_check)
    listing = actions.add_parser("modules", help="list the capture modules, built in and from "
                                                 "installed packages")
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(run=_modules)
    macos_build.add_parser(actions)
    leave_out_cli.add_parser(actions)
    screens_cli.add_parser(actions)

    upload = actions.add_parser("upload", help="send finished recordings to the server")
    upload.add_argument("--once", action="store_true",
                        help="make one pass over the ring and stop (default: keep going)")
    upload.set_defaults(run=_upload)
    reader_cli.add_parser(actions)


def _join(args: argparse.Namespace) -> int:
    dirs = paths.prepare(paths.dirs())
    known = pairing.load(dirs)
    if known is not None:
        waiting = []
        with contextlib.suppress(OSError):      # of which `jobos client leave` says more
            waiting = run.unsent(dirs)
        print(f"jobos: this computer is paired with {known.server} for {_job(known)}. "
              "Run `jobos client leave` first to pair it anew."
              + (f" That offers the server {_recordings(waiting)} that it does not have yet. "
                 "`jobos client leave --delete-recordings` deletes "
                 f"{'it' if len(waiting) == 1 else 'them'} instead." if waiting else ""),
              file=sys.stderr)
        return 1
    try:
        api = Api(args.server, own=proof.of_code(dirs, args.code))
    except ValueError as error:
        print(f"jobos: {error}", file=sys.stderr)
        return 1
    try:
        api.health()
        answer = api.pair(args.code, args.name or computer_name())
    except Unreachable as error:
        print(f"jobos: {error}", file=sys.stderr)
        return 1
    except Refused as refused:
        print(f"jobos: {refused}", file=sys.stderr)
        return 1
    finally:
        api.close()
    made = pairing.Pairing(server=api.server, client=answer["client"], token=answer["token"],
                           job=answer["job"])
    before = pairing.recorded_for(dirs)
    try:
        unknown = pairing.ring_unknown(dirs)
        # Of a ring that is not kept, what a server has is deleted and not moved.
        have = (run.delivered(pairing.ring_dir(dirs), run.uploaded_file(dirs))
                if pairing.is_kept(dirs) else ())
        aside, where = run.set_aside(dirs, made)
    except OSError as error:
        return _not_paired(
            dirs, made, "a recording that was made for an earlier pairing could not be moved out "
                        f"of the ring ({error}), and it must not be sent for {_job(made)}",
            "make a new one, and try again once the recorder has closed its files")
    try:
        pairing.save(dirs, made)
    except OSError as error:
        # The first of the pairing's files holds the token, and none of a pairing that is
        # not in force may stay. The note of whom the ring was recorded for is left as it
        # is: if it was written, it names this server and job, and so does whatever
        # `set_aside` left in the ring.
        left = ""
        try:
            pairing.clear(dirs)
        except OSError as kept:
            left = (f" What was written of the pairing could not be removed ({kept}); `jobos "
                    "client leave` removes it.")
        return _not_paired(dirs, made, f"the pairing could not be saved ({error})",
                           "make a new one to try again", left)
    # Nothing records by this alone: `jobos setup` asks next whether the recorder shall start.
    print(f"This computer is paired for {_job(made)}: what it records goes to {made.server}.")
    if aside:
        whose = f"made for {before['job']}" if before else "made before this pairing"
        sent = sum(one.name in have for one in aside)
        never = len(aside) - sent
        print(f"{_recordings(aside)} that {_was(aside)} {whose}{'' if sent else ' and never sent'} "
              f"{_was(aside)} moved to {where}"
              + (f": {sent} that a server has, and {never} that {'was' if never == 1 else 'were'} "
                 "never sent" if sent and never else
                 f". A server has {'it' if sent == 1 else 'them'}" if sent else "")
              + ". Nothing there is sent to this server.")
    if unknown is not None:
        print(f"This command could not look for recordings of an earlier pairing. {unknown} What "
              f"lies there from before this computer recorded for {_job(made)} is not sent to this "
              "server, and the recorder sets it aside once it finds the directory.")
    return 0


_NOT_TOLD = ("The server could not be told, so it still lists this computer as paired; "
             "`jobos server revoke {}` ends the pairing there.")
_NOT_KNOWN = "The server no longer knows this computer: the pairing had already ended there."

_SERVER = {TOLD: "", NOT_TOLD: _NOT_TOLD, NOT_KNOWN: _NOT_KNOWN}


def _the_server(answer: str, client: str) -> str:
    """What is said of a server that was to learn that the pairing of the computer `client` has
    ended, for each answer of `Api.leave`. Of a server that took note, nothing is. The computer is
    named by what the server calls it, so that its owner can type the line there as it stands."""
    return _SERVER[answer].format(shlex.quote(client))


def _not_paired(dirs: paths.Dirs, made: pairing.Pairing, why: str, again: str,
                more: str = "") -> int:
    """End a pairing that the server has made and that this computer cannot take up, and
    say so in one line. Returns the status of the command.

    The server made the pairing a moment ago, and nothing will ever use it. It is told so
    with the token that came with the pairing, which is kept nowhere. `why` is what kept the
    computer from the pairing, `again` what the person does about the code, which is used
    up, and `more` a sentence to follow these.
    """
    server = _the_server(Api.leave(made.server, made.token,
                                   own=proof.of_pairing(dirs, made.client)), made.client)
    print(f"jobos: {why}. This computer was not paired. The code is used up: {again}.{more}"
          + (f" {server}" if server else ""), file=sys.stderr)
    return 1


def _recordings(segments: list) -> str:
    """`1 recording (2.0 KB)` or `3 recordings (6.0 KB)`."""
    return _counted(len(segments), sum(segment.size for segment in segments))


def _number(recordings: list) -> str:
    return _counted_only(len(recordings))


def _counted_only(count: int) -> str:
    return f"{count} recording{'' if count == 1 else 's'}"


def _counted(count: int, size: int) -> str:
    return f"{_counted_only(count)} ({_size(size)})"


def _was(segments: list) -> str:
    return "was" if len(segments) == 1 else "were"


def _deliver_the_last(dirs: paths.Dirs) -> bool:
    """Say that the last recordings are delivered first, which can take a while, and have it done
    (`leaving.deliver_the_last`)."""
    print(f"Delivering the last recordings first, for at most {LEAVE_SECONDS} seconds.",
          flush=True)
    return leaving.deliver_the_last(dirs, time)


def _leave(args: argparse.Namespace) -> int:
    dirs = paths.dirs()
    left = leaving.leave(dirs, args.delete_recordings, _deliver_the_last)
    if left.known is None:
        print("This computer was not paired.")
    else:
        print(f"This computer no longer records for {_job(left.known)}.")
        if said := _the_server(left.server, left.known.client):
            print(said)
    if back := left.came_back:
        print(f"{_recordings(back)} that you have had deleted {_was(back)} here again, and "
              f"{'is' if len(back) == 1 else 'are'} deleted now.")
    # What the server did not take, and then what is still on this computer now that it has left.
    there = [replace(one, here=False) for one in left.deletions]
    here = [replace(one, request=None) for one in deletions.as_they_stand(dirs)]
    # Why the ring is not found is said once, at the end.
    for line in describe.undeleted([*there, *here], time.time(),
                                   None if left.unknown is None else ""):
        print(line)
    if any(one.here for one in here):
        print(f"{describe.LIST.capitalize()} stays in {deletions.deletions_file(dirs)}, and keeps "
              "a later pairing from delivering it.")
    unsent = left.recordings
    if unsent:
        if left.still is not None:
            print(left.still.why(left.known.server))
        print(f"{_recordings(unsent)} that {_was(unsent)} not sent "
              f"{'is' if len(unsent) == 1 else 'are'} still in {pairing.ring_dir(dirs)}. "
              "`jobos client leave --delete-recordings` deletes "
              f"{'it' if len(unsent) == 1 else 'them'}.")
    if left.unknown is None:
        return 0
    there = "What this computer recorded can be in a directory that was not found"
    if args.delete_recordings:
        print(f"jobos: the recordings could not be deleted. {there}. {left.unknown} Then give the "
              "same command once more.", file=sys.stderr)
        return 1
    print(f"{there}, and was neither delivered nor deleted there. {left.unknown} After that, "
          "`jobos client leave --delete-recordings` deletes what is there.")
    return 0


def _delete(args: argparse.Namespace) -> int:
    """`jobos client delete`: read which stretch it names, and delete that (`_delete_stretch`)."""
    if args.end is not None and args.begin is None:
        args.refuse("--to goes with --from")
    dirs, now = paths.prepare(paths.dirs()), int(time.time())
    try:
        first, last = _stretch(args, now)
    except ValueError as error:
        print(f"jobos: {error}", file=sys.stderr)
        return 1
    try:
        return _delete_stretch(dirs, first, last, now, args.yes)
    except deletions.Unreadable as unreadable:
        return _without_the_list(unreadable)


def _without_the_list(unreadable: deletions.Unreadable) -> int:
    """Say why a command goes no further without the list of the deletions. Returns its status."""
    print(f"jobos: {describe.unreadable(unreadable)}", file=sys.stderr)
    return 1


def _delete_stretch(dirs: paths.Dirs, first: int, last: int | None, now: int, yes: bool) -> int:
    """Delete what was recorded from `first` to `last`, None for now: here, which
    `deletions.delete` does, and then on the server, which `deletions.ask` asks. The status is 0
    where both are complete."""
    # Nobody is asked for something that cannot be written down.
    earlier = {one.id for one in deletions.entries(dirs)}
    known, found = pairing.load(dirs), deletions.held(dirs, first, last)
    beyond = deletions.out_of_reach(dirs, first, last)
    lost, at = pairing.ring_unknown(dirs) is not None, pairing.ring_dir(dirs)
    # The ring looks empty as well while the disk of the recordings is away. Where there is a server
    # it turns away what the disk brings back, and without one nothing else tells of it. A recorder
    # that still records elsewhere explains it. The deletion can empty the ring by itself, so this
    # is looked at before.
    empty = known is None and not lost and not beyond and not ring.list_segments(at)
    if known is None and not found and not beyond and not lost:
        if empty:
            # The deletion is not written down for the disk's return: nobody has been told what it
            # would take, and a mistyped day would take what the disk brings back. A `--last` would
            # name another time then.
            begin, end = (datetime.fromtimestamp(one).isoformat() for one in (first, last or now))
            print(f"jobos: nothing was deleted. There is no recording at all in {at}, and this "
                  "computer is not paired with a server that could have one. If its recordings "
                  "lie on a disk that is not connected, they are still there, and nothing was "
                  "written down to delete them later. Connect the disk and run: jobos client "
                  f"delete --from {begin} --to {end}", file=sys.stderr)
            return 1
        print("This computer has no recording of that time, and it is not paired with a server "
              "that could have one. Nothing is to be deleted.")
        return 0
    asked = deletions.Beforehand()
    if known is not None:
        try:
            asked = deletions.look(dirs, known, first, last or now)
        except KeyboardInterrupt:
            print("\nNothing was deleted.")
            return 1
    log = bool(deletions.windows(dirs, deletions.Deletion("", first, last, now), found))
    if not _agreed(_what_goes(found, first, last, known, now, lost, beyond, asked, log), yes):
        return 1
    entry, refused, before = None, None, pairing.whose_pause(dirs)
    try:
        entry = deletions.add(dirs, first, last, known)
        done = deletions.delete(dirs, entry)
        entry = done.entry
        if known is not None:
            api = Api.of(dirs, known)
            try:
                entry = deletions.ask(dirs, entry, api)
            except (Unreachable, Refused) as error:
                refused = error
            finally:
                api.close()
    except KeyboardInterrupt:
        if any(one.id not in earlier for one in deletions.entries(dirs)):
            stands = ("The deletion is written down: nothing of that time is sent, and the "
                      "recorder goes on with it by itself.")
        elif entry is None:
            stands = "Nothing was written down or removed. Run the command again."
        else:
            stands = "The deletion itself is complete."       # the recorder can have finished it
        print()         # below the sign that the terminal wrote for the Ctrl-C
        print(f"jobos: the command was ended before it was done. {stands}", file=sys.stderr)
        return 1
    return _what_went(dirs, done, entry, asked, refused, before, empty)


def _stretch(args: argparse.Namespace, now: int) -> tuple[int, int | None]:
    """The stretch that the words of `jobos client delete` ask for, in seconds since 1970: its
    first moment, and the moment at which it ends, None for now. Raises `ValueError` for words
    that name none, or one that reaches past now."""
    from jobos.server import clock
    from jobos.server.cli import _moment

    begin, today = args.begin, date.fromtimestamp(now)
    if args.last is not None:
        return max(0, now - _duration(args.last)), None
    if args.day is not None:
        day = clock.typed_day(args.day, today)
        if day > today:
            raise ValueError(f"{day} is still to come")
        if day < today:
            first, last = (int(datetime(one.year, one.month, one.day).timestamp())
                           for one in (day, day + timedelta(days=1)))
            return first, last
        begin = f"{day}T00:00:00"       # and what was recorded on it so far
    # A time without its day is one of today, and at the end one of the day of the beginning.
    first = max(0, _moment(clock.on_day(begin, today)))
    if first >= now and clock.on_day(begin, today) != begin:
        raise clock.to_come(today, {"--from": begin, "--to": args.end})
    if first >= now:
        raise ValueError(f"the stretch has to begin in the past, not at {begin}")
    if args.end is None:
        return first, None
    last = _moment(clock.on_day(args.end, date.fromtimestamp(first)))
    if last > now:
        raise ValueError(f"{args.end} is still to come. Without --to the stretch reaches to now")
    if last <= first:
        raise ValueError("--to has to be later than --from")
    return first, last


def _without(option: str, command: argparse.ArgumentParser) -> Callable[[list[str]], str | None]:
    """What a command says of a duration that was typed without its option: the line that has both,
    for the person to type. Nothing is paused or deleted by a guess. A number alone is said as
    minutes there."""
    def says(typed: list[str]) -> str | None:
        words = [word for word in typed if word != "--yes"]
        if len(words) != 1:
            return None
        duration = words[0] + "m" if words[0].isdecimal() else words[0]
        try:
            _duration(duration)
        except ValueError:
            return None
        return (f"{option} is missing before {words[0]} (try `{command.prog} {option} "
                f"{duration}`)")
    return says


def _duration(words: str) -> int:
    """How many seconds a duration such as 15m has. Raises `ValueError` for what is none."""
    found = re.fullmatch("([0-9]*[1-9][0-9]*)([smh])", words)
    if found is None:
        raise ValueError(f"not a duration: {words} (try 15m, 90s or 2h)")
    return int(found[1]) * {"s": 1, "m": 60, "h": 3600}[found[2]]


def _what_goes(found: list[deletions.Held], first: int, last: int | None,
               known: pairing.Pairing | None, now: int, lost: bool = False,
               beyond: list[deletions.Held] | None = None,
               asked: deletions.Beforehand = deletions.Beforehand(), log: bool = False) -> str:
    """What `jobos client delete` is about to delete of the stretch from `first` to `last`, and
    where. `found` is what this computer holds of it, and `lost` says that its ring is not found,
    so that nobody can count what that holds. `beyond` is what the recorder holds of it in another
    directory (`deletions.out_of_reach`), which stays. `asked` is what the server says of it, and
    `log` whether this computer still has some of the log of its windows.

    The stretch is named as it was asked for. More than that goes, because a recording goes as a
    whole, and how far those reach stands behind it (`_how_far`).
    """
    here = (f"{_number(found)} here ({_size(sum(one.size for one in found))})" if found
            else "no recordings here" if not beyond
            else "no recordings in the directory that the recorder's settings name now")
    if lost:
        there = "the recordings in its ring, which is not found now"
        here = f"{here} and {there}" if found else there
    said = [f"This deletes what this computer recorded {_from_to(first, last or now, now)}: "
            f"{here}{_what_goes_there(known, asked, now)}"]
    if known is not None and not asked.refusal and _may_go(asked, "windows"):
        said.append("The log of the windows of that time is deleted.")
    elif log:
        said.append("What this computer still has of the log of the windows of that time is "
                    "deleted.")
    if known is not None and not asked.refusal:
        said += [f"{words}." for kind, (words, _) in _COUNTED_WHERE_THERE.items()
                 if asked.answer is None or asked.answer.get(kind)]
    aside = Counter(one.job for one in found if one.job is not None)
    if aside:
        whose = " and ".join(
            f"{count} {'was' if count == 1 else 'were'} made for "
            f"{'a job that is not known' if job == 'unknown' else job}"
            for job, count in aside.items())
        said.append(f"Of the recordings here, {whose}: "
                    f"{'it was' if aside.total() == 1 else 'they were'} set aside when this "
                    "computer was paired anew.")
    how_far = _how_far(found, first, last or now, known, now, lost, asked)
    if how_far:
        said.append("A recording that holds some of that time is deleted as a whole, and any other "
                    f"stays. {how_far}")
    said += _what_stays_there(known, asked)
    if beyond:
        said.append(f"It does not delete {_number(beyond)} of that time "
                    f"({_size(sum(one.size for one in beyond))}) in {beyond[0].path.parent}, "
                    "where the recorder records.")
    return " ".join([*said, "It cannot be undone."])


_COUNTED_WHERE_THERE = {
    "calendars": ("What was read of a calendar on the screen at that time is deleted",
                  "what was read of a calendar at that time"),
    "preparations": ("What was prepared for a meeting since then is deleted, because it can hold "
                     "words of that time",
                     "what was prepared for a meeting since then"),
}
"""What a server deletes of which it says how much there is ever since it keeps any, in the words of
the question and in those of the answer. One that names no number has none, unlike `_may_go`."""


def _may_go(asked: deletions.Beforehand, kind: str) -> bool:
    """Whether the server deletes something of a kind that its answer counts. What it has not
    counted can be there: a server that has not answered counts nothing, and that of an older JobOS
    leaves out some kinds."""
    return asked.answer is None or asked.answer.get(kind) != 0


def _records_of(answer: dict, now: float) -> str:
    """The records of meetings that a server deletes, by the times of these meetings. Empty where
    none goes, and where the answer has their number alone, as that of an older JobOS."""
    of = [" to ".join(describe.moment(one[end], now, "%H:%M") for end in ("from", "to"))
          for one in answer.get("records_of", ())]
    if len(of) < 2:
        return "".join(f"the record of the meeting of {one}" for one in of)
    return f"the records of the meetings of {', '.join(of[:-1])} and {of[-1]}"


def _what_goes_there(known: pairing.Pairing | None, asked: deletions.Beforehand,
                     now: float) -> str:
    """What the server deletes, as the end of the sentence that has begun with what goes here, and
    what follows from it. A kind of which it has nothing is not named."""
    if known is None:
        return ". This computer is not paired, so no server is asked."
    if asked.refusal:
        return f". Its server ({_job(known)}) does not delete it{asked.refusal}"
    kinds = ["the recordings of that time"]
    if asked.answer is not None:
        count, size = asked.answer["recordings"], asked.answer["bytes"]
        if not count:
            whose = " from the present pairing" if asked.answer.get("earlier") else ""
            return (f". Its server ({_job(known)}) has no recording of that time{whose}, and takes "
                    "none later.")
        kinds = [f"{_counted(count, size)} of that time"]
    if _may_go(asked, "with_words"):
        kinds.append("the words read from them")
    if _may_go(asked, "so_far"):        # a computer has one of them at a time
        kinds.append("the words heard in them of a meeting that may still be going on")
    if _may_go(asked, "downloads"):
        kinds.append("the downloads made from them")
    if meetings := _may_go(asked, "meetings"):
        kinds.append("the transcripts of the meetings in it")
    if records := _records_of(asked.answer or {}, now):
        kinds.append(records)
    # A statement is the agent's or the person's own, and both go.
    if written := [words for words, kind in (("the records", "notes"),
                                             ("the statements", "statements"))
                   if _may_go(asked, kind) and not (records and kind == "notes")]:
        kinds.append(f"{' and '.join(written)} about "
                     f"{'those meetings' if meetings else 'meetings in it'}")
    if _may_go(asked, "work"):
        kinds.append("the hours of that time in the pieces of work")
    listed = " and ".join(kinds) if len(kinds) < 3 else f"{', '.join(kinds[:-1])}, and {kinds[-1]}"
    said = [f", and on its server ({_job(known)}) {listed}."]
    if meetings:
        said.append("Where enough of a meeting is left, it has a new transcript with the words of "
                    "the recordings that are left.")
    if _may_go(asked, "promises"):
        count = (asked.answer or {}).get("promises")
        said.append(f"{count} promises leave the list of tasks with their statements."
                    if count not in (None, 1) else
                    f"{'A' if count is None else 1} promise leaves the list of tasks with its "
                    "statement.")
    if _may_go(asked, "replies"):
        said.append("A reply to a colleague that names something of that time as what it rests on "
                    "loses its words there.")
    if _may_go(asked, "tasks"):
        said.append("What was said of a task goes where it names something of that time as what it "
                    "rests on.")
    return " ".join(said)


def _what_stays_there(known: pairing.Pairing | None, asked: deletions.Beforehand) -> list[str]:
    """What the server keeps of a stretch that it deletes, a sentence for each kind, or why nobody
    knows it."""
    if asked.silent is not None:
        words = deletions.words_of(asked.silent)
        if isinstance(asked.silent, Unreachable):
            first = f"{words[0].upper()}{words[1:]}, and what the server" \
                if isinstance(asked.silent, Stranger) else f"{words}, so what it"
            return [f"{first} has of that time is not known now. While the recorder runs, it asks "
                    "the server again by itself until that is deleted."]
        return ["The server's JobOS is an older one, which does not say beforehand what it has of "
                "that time." if asked.silent.error == "bad_request" else
                f"The server does not say now what it has of that time: {words}."]
    if asked.answer is None:
        return []
    return [*(_out_of_reach(asked.answer, known.job.get("slug", "JOB"))
              if asked.answer["removed"] else []),
            *filter(None, [_from_an_earlier_pairing(asked)])]


def _from_an_earlier_pairing(asked: deletions.Beforehand) -> str:
    """What stays at the server because this computer delivered it under an earlier pairing, as a
    sentence. Empty where nothing does, or where the server has not said it."""
    earlier = (asked.answer or {}).get("earlier")
    if not isinstance(earlier, int) or not earlier:
        return ""
    one = earlier == 1
    return (f"{_counted_only(earlier)} of that time, which this computer delivered under an "
            f"earlier pairing, {'stays' if one else 'stay'} there until the server's owner deletes "
            f"{'it' if one else 'them'}.")


def _from_to(begins: int, ends: int, now: int) -> str:
    """The two moments of a stretch, for the question. One that has not come yet is now."""
    to = "now" if ends >= now else describe.moment(ends, now)
    return f"from {describe.moment(max(0, begins), now)} to {to}"


def _how_far(found: list[deletions.Held], first: int, last: int,
             known: pairing.Pairing | None, now: int, lost: bool,
             asked: deletions.Beforehand) -> str:
    """How far the recordings reach that a deletion of the stretch from `first` to `last` removes,
    as a sentence. Empty where nothing goes that was not asked for.

    What is here tells it, and a server that has answered. What another server has this computer
    does not know, nor what a ring holds that is not found (`lost`). There it is how far a recording
    of the stretch can reach (`_reach`), or further where one that is here does.
    """
    said = []
    if found and not lost:
        begins, ends = min(one.start for one in found), max(one.until for one in found)
        if deletions.being_written(found):
            ends = max(ends, now)
        if begins < first or ends > last:
            said.append(f"what is deleted here reaches {_from_to(begins, ends, now)}")
    unsaid = known is not None and asked.answer is None and not asked.refusal
    if unsaid or lost:
        where = " and ".join(["here"] * lost + ["on the server"] * unsaid)
        begins, ends = _reach(first, last)
        begins = min([begins, *(one.start for one in found)])
        ends = max([ends, *(one.until for one in found)])
        said.append(f"what is deleted {where} can reach {_from_to(begins, ends, now)}")
    if asked.answer is not None and (span := asked.answer["removed"]) and (
            span["from"] < first or span["to"] > last):
        said.append("what is deleted on the server reaches "
                    f"{_from_to(span['from'], span['to'], now)}")
    sentence = ", and ".join(said)
    return sentence and f"{sentence[0].upper()}{sentence[1:]}."


def _reach(first: int, last: int) -> tuple[int, int]:
    """The first and the last moment that a recording can hold which holds one from `first` up to
    and not including `last`, where nobody knows when it ended (`ring.may_hold`)."""
    begins, ends = first, last
    while ring.may_hold(begins - 1, None, first, last):
        begins -= 1
    while ring.may_hold(last - 1, None, ends + 1, math.inf):
        ends += 1
    return begins, ends


def _agreed(plan: str, yes: bool) -> bool:
    """Whether the person wants what `plan` says. With `yes` they have said so already."""
    from jobos.setup import Terminal        # which uses this module itself

    if yes:
        print(plan)
        return True
    terminal = Terminal()
    if not terminal.interactive():
        print("jobos: this deletes recordings, and nobody is there to be asked. `--yes` deletes "
              "them without the question.", file=sys.stderr)
        return False
    try:
        answer = terminal.line(f"{plan} Go on? [y/N]")
    except (KeyboardInterrupt, EOFError):
        print()
        answer = ""
    if answer.lower() in ("y", "yes"):
        return True
    print("Nothing was deleted.")
    return False


def _what_went(dirs: paths.Dirs, done: deletions.Cleared, entry: deletions.Deletion,
               asked: deletions.Beforehand, refused: Exception | None, before: str | None,
               empty: bool) -> int:
    """Say what `jobos client delete` has deleted here and on the server, and what it has not.
    `asked` is what the server said of the stretch before that, `refused` why it did not take the
    request now, and `before` whose pause was in force when the command began
    (`pairing.whose_pause`). `empty` says that the ring held no recording then and that there is no
    server to ask. Returns the status of the command."""
    now, said, trouble, whose = time.time(), [], [], pairing.whose_pause(dirs)
    if done.removed:
        said.append(f"Deleted here: {_with_them(len(done.removed), done.log)} "
                    f"{describe.moment(min(one.start for one in done.removed), now)} to "
                    f"{describe.moment(max(one.until for one in done.removed), now)}.")
    elif done.log:
        said.append("Deleted here: the log of the windows of that time.")
    elif not done.entry.here:
        said.append("Nothing of that time was on this computer.")
    if done.kept:
        them = "it" if len(done.kept) == 1 else "them"
        why = ("recording was allowed again before the recorder had closed its files"
               if whose is None else "the recorder did not close its files within "
                                     f"{deletions.CLOSE_SECONDS} seconds")
        trouble.append(
            f"{why}, so {' and '.join(one.path.name for one in done.kept)} {_was(done.kept)} not "
            f"deleted: it may still be writing {them}. Nothing of {them} is sent, and the recorder "
            f"deletes {them} as soon as it can. To go on at once: `jobos client stop`, then the "
            "same command.")
    if done.failed:
        them = "it" if len(done.failed) == 1 else "them"
        names = ", ".join(f"{one.path} ({error.strerror or error})" for one, error in done.failed)
        trouble.append(
            f"{names} could not be deleted. Nothing of {them} is sent, and the recorder deletes "
            f"{them} as soon as it can.")
    if done.beyond:
        one, at = len(done.beyond) == 1, done.beyond[0].path.parent
        trouble.append(
            f"{_number(done.beyond)} of that time {'is' if one else 'are'} not deleted. "
            f"{'It is' if one else 'They are'} in {at}, where the recorder records: it was started "
            "before its settings were changed, and a deletion looks into the directory that they "
            f"name now. Name {at} as `root` in {dirs.config / 'recorder.json'} and give the same "
            f"command once more, or remove the {'file' if one else 'files'} there by hand.")
    if done.unknown is not None:
        trouble.append(
            "what this computer recorded of that time can still be on it, because its ring is not "
            f"found now. {done.unknown} The deletion is written down: nothing of that time is "
            "sent, and the recorder deletes it once it finds the ring.")
    elif done.entry.here and not (done.kept or done.failed or done.beyond):
        trouble.append(
            "something of that time is still on this computer. Nothing of it is sent, and the "
            "recorder deletes it as soon as it can.")
    if empty:
        trouble.append(
            f"there is no recording at all in {pairing.ring_dir(dirs)}. If the recordings of this "
            "computer lie on a disk that is not connected, what they hold of that time is still "
            "there. The deletion is written down: nothing of it is sent, and the recorder deletes "
            "it once the disk is back.")
    if entry.answer is not None:
        left = entry.answer["unfinished"]
        if entry.answer["removed"] or not left:
            said.append(_what_went_there(entry.answer, now, entry.job.get("slug", "JOB"),
                                         _from_an_earlier_pairing(asked)))
        if left:
            trouble.append(
                f"the server has not removed everything of it yet: {describe.things(left)} "
                f"{'is' if left == 1 else 'are'} left, and it goes on with "
                f"{'it' if left == 1 else 'them'} by itself.")
    elif entry.request == deletions.CLOSED:
        trouble.append(f"the server does not delete it{entry.refusal()}")
    elif refused is not None:
        words = " ".join(str(refused).split()).rstrip(".")
        trouble.append(
            (words if isinstance(refused, Unreachable)
             else f"the server does not delete it now and says: {words}")
            + ". The server still has its recordings of that time. While the recorder runs, it "
              "asks the server again by itself; `jobos client status` says as long as the "
              "deletion waits.")
    # What a server keeps of an earlier pairing it says beforehand or not at all.
    complete = not trouble and not _from_an_earlier_pairing(asked) and (
        entry.answer is None or asked.answer is not None)
    for line in _of_the_time_asked_for(done, entry, now, complete, said):
        print(line)
    if deletions.pauses(whose):
        print(describe.PAUSED_FOR_A_DELETION)
    elif whose is not None:
        how = ", as it was before" if whose == before else ", because you paused it meanwhile"
        until = pairing.ends_at(whose)
        if until is None:
            print(f"Recording is paused{how}. `jobos client resume` allows it again.")
        else:
            print(*describe.paused_for_a_time(until, now, how))
    elif done.paused:
        # The recorder ends the share itself for a pause, so it knows by then whether the desktop
        # had ended it, and decides some seconds later whether that was the person.
        capture = _read(pairing.recorder_dir(dirs) / "status.json").get("capture")
        ended = isinstance(capture, dict) and capture.get("share_ended") is True
        print(describe.SHARE_ENDED if ended else "Recording goes on.")
    print("The logs of this computer are kept: they say when it recorded, and nothing of what it "
          "recorded.")
    for line in trouble:
        print(f"jobos: {line}", file=sys.stderr)
    return 1 if trouble else 0


def _of_the_time_asked_for(done: deletions.Cleared, entry: deletions.Deletion, now: float,
                           complete: bool, said: list[str]) -> list[str]:
    """The lines `said`, which count what went, and with them what became of the time that was asked
    for: nothing of it is left where the deletion is `complete`, which stands first. How far the
    recordings that went reach before it and after it is said as a part (`describe.went_whole`)."""
    there = (entry.answer or {}).get("removed")
    went = [(one.start, one.until) for one in done.removed]
    went += [(there["from"], there["to"])] if there else []
    if not went:
        return said
    begins, ends = min(begin for begin, _end in went), max(end for _begin, end in went)
    # A recording that was never closed counts to the end of its period, which can be still to come.
    whole = describe.went_whole(
        describe.moment(begins, now) if begins < entry.first else None,
        describe.moment(ends, now) if entry.last < min(ends, entry.asked) else None)
    if not complete:
        return [*said, *([whole] if whole else [])]
    everything = (f"Deleted: everything from {describe.moment(entry.first, now)} to "
                  f"{describe.moment(entry.last, now)}, "
                  f"{'here' if entry.answer is None else 'here and on the server'}.")
    return [f"{everything} {whole}".rstrip(), *said]


def _with_them(recordings: int, log: object, words: object = None) -> str:
    """So many recordings that were deleted and what went with them, up to the word before their
    time: the `words` that were read from them, and the `log` of the windows."""
    went = [_counted_only(recordings)]
    if words:
        went.append(f"the words read from {'it' if recordings == 1 else 'them'}")
    if log:
        went.append("the log of the windows")
    return (f"{went[0]} from" if len(went) == 1 else
            f"{', '.join(went[:-1])} and {went[-1]}, from")


def _what_went_there(answer: dict, now: float, job: str = "JOB", stays: str = "") -> str:
    """What a server has deleted, as its answer to the request counts it. `job` is what the job is
    called in the commands that show more of it, and `stays` what `_from_an_earlier_pairing` says of
    the same stretch. The server of an older JobOS counts neither the
    `windows` nor the `promises`, the `tasks` or the recordings `with_words`, and no server counts
    them for a request that it is given once more. So the log of the windows can have gone without
    a word in the answer, and where that names nothing, only what is there now is told."""
    span = answer.get("removed")
    others = [words for kind, (_, words) in _COUNTED_WHERE_THERE.items() if answer.get(kind)]
    if not isinstance(span, dict):
        gone = ["the log of the windows of that time"] * bool(answer.get("windows")) + others
        told = (f"Deleted on the server: {' and '.join(gone)}." if gone else
                f"The server has nothing of that time{' from the present pairing' * bool(stays)}.")
        return f"{told} {stays}".rstrip()
    beside = _with_them(answer["recordings"], answer.get("windows"), answer.get("with_words"))
    said = [f"Deleted on the server: {beside} "
            f"{describe.moment(span['from'], now)} to {describe.moment(span['to'], now)}"]
    meetings, notes = answer.get("meetings"), answer.get("notes")
    if meetings:
        said.append("1 meeting loses the words of that time" if meetings == 1 else
                    f"{meetings} meetings lose the words of that time")
    if answer.get("so_far"):
        said.append("a meeting that may still be going on loses the words of that time")
    if records := _records_of(answer, now):
        said.append(f"{records} {'is' if notes == 1 else 'are'} deleted")
    elif notes:
        said.append("1 record of a meeting is deleted" if notes == 1 else
                    f"{notes} records of meetings are deleted")
    statements = answer.get("statements")       # which the server of an older JobOS does not name
    if isinstance(statements, int) and statements:
        said.append("1 statement from a meeting is deleted" if statements == 1 else
                    f"{statements} statements from meetings are deleted")
    if downloads := answer.get("downloads"):        # an older server counts none
        said.append("1 download made from them is deleted" if downloads == 1 else
                    f"{downloads} downloads made from them are deleted")
    if promises := answer.get("promises"):
        said.append("1 promise leaves the list of tasks" if promises == 1 else
                    f"{promises} promises leave the list of tasks")
    replies = answer.get("replies")             # as `statements`
    if isinstance(replies, int) and replies:
        said.append("1 reply loses its words" if replies == 1 else
                    f"{replies} replies lose their words")
    if tasks := answer.get("tasks"):
        said.append(f"what was said of {tasks} task{'' if tasks == 1 else 's'} goes")
    work = answer.get("work")                   # as `statements`
    if isinstance(work, int) and work:
        said.append("1 piece of work loses the time of these recordings" if work == 1 else
                    f"{work} pieces of work lose the time of these recordings")
    said += [f"{words} is deleted" for words in others]
    # Which only a server names that hands out meetings, and only where there is one.
    return " ".join(["; ".join(said) + ".", *filter(None, [stays]), *_out_of_reach(answer, job), *(
        f"A record of the meeting of {describe.moment(one['from'], now)} to "
        f"{describe.moment(one['to'], now)} was being written. It is not kept, but its message may "
        "still arrive." for one in answer.get("being_written", []))])


def _out_of_reach(answer: dict, job: str) -> list[str]:
    """What the deletion on the server does not reach, a sentence for each number that the answer
    has, with the command that lists more. An older server gives neither number. A day is one by
    this computer's clock, as every time that the command prints, and the job can have another."""
    said, span = [], answer["removed"]
    days = list(dict.fromkeys(time.strftime("%Y-%m-%d", time.localtime(span[end]))
                              for end in ("from", "to")))
    titles, agents = answer.get("titles_left"), answer.get("read_by")
    if isinstance(titles, int) and titles:
        which = ("1 title of a piece of work was given for that time and stays" if titles == 1 else
                 f"{titles} titles of pieces of work were given for that time and stay")
        said.append(f"{which}: on the server's computer `jobos server work {job} --week {days[0]}` "
                    "lists the pieces of that week.")
    if isinstance(agents, int) and agents:
        who, kept = ("1 agent has", "it has") if agents == 1 else (f"{agents} agents have",
                                                                   "they have")
        lists = " and ".join(f"`jobos server reads {job} --of {day}`" for day in days)
        said.append(f"{who} read some of that time, and no deletion reaches what {kept} kept of "
                    f"it: on the server's computer {lists} "
                    + ("lists what was read of that day." if len(days) == 1 else
                       "list what was read of these days."))
    return said


def _status(args: argparse.Namespace) -> int:
    from jobos import connect       # which uses the server's modules

    dirs = paths.dirs()
    known = pairing.load(dirs)
    found = run.report(dirs)
    if args.json:
        shown, unreadable = dict(found), None
        shown["pairing"] = ({"server": known.server, "client": known.client, "job": known.job}
                            if known else None)
        shown["deletions"] = shown["deletions_unreadable"] = None
        try:
            shown["deletions"] = describe.for_programs(
                deletions.as_they_stand(dirs), time.time(), pairing.ring_unknown(dirs))
        except deletions.Unreadable as error:
            shown["deletions_unreadable"], unreadable = describe.unreadable(error), error
        shown["agent_entries"] = [{"agent": one.agent, "job": one.job, "file": one.file}
                                  for one in connect.entries(dirs)]
        print(json.dumps(shown, indent=2))
        return 0 if unreadable is None else _without_the_list(unreadable)
    if known is None:
        print("Not paired. Pair this computer with: jobos client join SERVER CODE")
    else:
        print(f"Paired with {known.server}, recording for {_job(known)}.")
    now, held, whose = time.time(), _held(dirs), pairing.whose_pause(dirs)
    runs = describe.runs(found["recorder"], now, held)
    # Reading the version takes longer than the rest of this command, and only a recorder
    # that runs is held against it.
    installed = about.version() if runs else None
    # How the recorder is started is said of one that does not run and of one that was
    # started from another JobOS. Only then is the system asked whether an entry starts it.
    to_start = not runs or describe.from_another(found["recorder"], installed)
    entry = to_start and _starts_at_login()
    unheard = autostart.unheard("client") if entry and not found["recorder"] else ""
    for line in describe.lines(found["recorder"], now, entry=entry, held=held,
                               installed=installed, paused=whose is not None,
                               left_out=(
                                   *screens_cli.in_the_status(dirs, found["recorder"], now),
                                   *leave_out_cli.in_the_status(dirs, found["recorder"], now),
                                   *plasma.in_the_status(found["recorder"])),
                               unheard=unheard, paired=known is not None):
        print(line)
    # Of one that goes on as it is it is said where the next login does not start it.
    off = "" if to_start else _switched_off()
    if off:
        print(off)
    if known is not None and (gone := _programs_gone(runs)):
        print(gone)
    named = pairing.ring_dir(dirs)
    if runs and not found["recorder"].get("ring_away") and named.is_absolute():
        # One that waits says by itself which ring it waits for.
        at = pairing.recorder_dir(dirs)
        if os.path.realpath(at) != os.path.realpath(named):
            print(describe.by_other_settings(at, named))
    until = pairing.ends_at(whose)
    if until is not None:
        print(*describe.paused_for_a_time(until, now))
    elif whose is not None:
        print(describe.PAUSED_FOR_A_DELETION if deletions.pauses(whose) else describe.PAUSED)
    still = None if known is None else run.standstill(dirs, known)
    if still is not None:
        print(still.why(known.server), still.waits(runs, time.time()))
    if known is not None and (waits := run.windows_wait(dirs, known)):
        print(waits)
    try:
        undeleted = describe.undeleted(deletions.as_they_stand(dirs), now,
                                       pairing.ring_unknown(dirs))
    except deletions.Unreadable as unreadable:
        return _without_the_list(unreadable)
    for line in undeleted:
        print(line)
    held, earlier = ring.list_segments(pairing.ring_dir(dirs)), run.of_an_earlier_pairing(dirs)
    # The ring keeps the newest recording of each track, delivered or not.
    waiting = f", {len(run.unsent(dirs)) or 'none'} still to be delivered" if held else ""
    print(f"{_recordings(held)} in the ring at {pairing.ring_dir(dirs)}{waiting}.")
    for refused in run.unread(dirs) if known is not None else ():
        print(_waits_unread(refused))
    if earlier:
        be, they, them = (("is", "It is", "it") if len(earlier) == 1
                          else ("are", "They are", "them"))
        print(f"{len(earlier)} of these {be} from before this pairing. {they} not sent, and the "
              f"recorder sets {them} aside while it runs.")
    try:
        if known is not None:
            pairing.recorded_since(dirs, known)
    except OSError as error:
        print(f"Nothing is sent: {paths.refused(error)}.")
    # A computer that is not paired is not meant to record, so nobody misses the icon there.
    if known is not None and (amiss := icon.amiss()):
        print(amiss)
    print("The reader of your chats is on; `jobos client reader status` says how it goes."
          if reader_run.switch(dirs).on else "The reader of your chats is off.")
    entered = connect.told(dirs)
    if entered:
        print(entered)
    for line in filter(None, (own_files.told_of_closing(dirs), newer.line(dirs))):
        print(line)
    return 0


def _starts_at_login() -> bool:
    """Whether the entry that starts the recorder at login is installed, and with it which of the
    two commands of `describe` starts one that does not run: the rule by which the server's is
    named too (`autostart.start_with`). A system on which that cannot be asked reads as one without
    the entry."""
    try:
        return bool(autostart.status("client")["installed"])
    except (autostart.Unsupported, autostart.Failed):
        return False


def _switched_off() -> str:
    """That the next login does not start the recorder, because the person has switched its entry
    off in the system's settings, with what switches it on, as `jobos client autostart status`
    says it. Empty where there is no entry and where it starts the recorder. macOS and Windows
    have such settings. No other system is asked, where that would start a program for nothing."""
    if _system() not in ("darwin", "win32"):
        return ""
    found = autostart.status("client")
    return (found["detail"].partition("\n")[0]
            if found["installed"] and not found["starts"] else "")


def _pause(args: argparse.Namespace) -> int:
    flag, now = pairing.paused_flag(paths.prepare(paths.dirs())), time.time()
    if args.duration is None:
        pairing.pause(flag)
        print(describe.PAUSED)
        return 0
    try:
        until = math.ceil(now + _duration(args.duration))
        said = describe.paused_for_a_time(until, now)
    except ValueError as error:
        print(f"jobos: {error}", file=sys.stderr)
        return 1
    except (OverflowError, OSError):    # the calendar of this system does not reach so far
        print(f"jobos: {args.duration} is too long. Without --for the pause lasts until `jobos "
              "client resume`.", file=sys.stderr)
        return 1
    pairing.pause(flag, until)
    print(*said, sep="\n")
    return 0


def _resume(args: argparse.Namespace) -> int:
    """End the pause. Somebody can have typed `stop` and not `pause` before, so where no recorder
    runs this says so as the status does, and what starts one.

    The pause ends before anything else of the home is asked for: no other fault in it keeps a
    person from that. Where such a fault hides whether a recorder runs, the status names it."""
    dirs = paths.dirs()
    pairing.resume(pairing.paused_flag(dirs))
    try:
        recorder, now = files.read_json(pairing.recorder_dir(dirs) / "status.json"), time.time()
        held = _held(dirs)
    except (OSError, ValueError):
        print("Recording is allowed again.")
        return 0
    if describe.runs(recorder, now, held):
        print("Recording is allowed again.")
        return 0
    entry = _starts_at_login()
    unheard = autostart.unheard("client") if entry and not recorder else ""
    print("jobos: recording is allowed again, but nothing is recorded.",
          *describe.lines(recorder, now, entry=entry, held=held, unheard=unheard),
          file=sys.stderr)
    return 1


def _upload(args: argparse.Namespace) -> int:
    dirs = paths.prepare(paths.dirs())
    if not args.once:
        logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
        stop = threading.Event()
        try:
            run.upload_until(stop, dirs)
        except KeyboardInterrupt:
            pass
        return 0
    known = pairing.load(dirs)
    if known is None:
        print("jobos: this computer is not paired", file=sys.stderr)
        return 1
    api = Api.of(dirs, known)
    try:
        done = run.uploader_for(dirs, api).run_once()
        api.status(run.report(dirs, done))
        run.answered(dirs)
        run.send_windows(dirs, known, api)
    except Refused as refused:
        # A pairing that the server has ended is forgotten here as the loop of `jobos
        # client run` forgets it, or this computer would go on recording for a server that
        # takes nothing.
        how = run.forget_ended(dirs, known, refused)
        if how:
            print(f"jobos: {how}, and this computer no longer records for {_job(known)}.",
                  file=sys.stderr)
        else:
            print(f"jobos: {refused}", file=sys.stderr)
        return 1
    except Unreachable as error:
        run.unanswered(dirs, known, error)
        print(f"jobos: {error}", file=sys.stderr)
        return 1
    finally:
        api.close()
    print(f"Sent {_counted(len(done.sent), done.sent_bytes)}; "
          f"{done.waiting} {'is' if done.waiting == 1 else 'are'} waiting.")
    if done.aside:
        was = _was(done.aside)
        print(f"{_number(done.aside)} that {was} made before this pairing {was} moved to "
              f"{run.set_aside_dir(dirs)}. Nothing there is sent to this server.")
    for unread in done.unread.values():
        print(_waits_unread(unread))
    if done.unmoved is not None:
        print("A recording that was made before this pairing is not sent and could not be set "
              f"aside: {paths.refused(done.unmoved)}. The recorder tries it again while it runs.")
    if done.deleted:
        print(f"The server had deleted the stretch of {_number(done.deleted)}, "
              f"{'which is' if len(done.deleted) == 1 else 'which are'} deleted here as well.")
    if done.undeleted:
        them = "it" if len(done.undeleted) == 1 else "them"
        print(f"The server had deleted the stretch of {_number(done.undeleted)}, which could not "
              f"be deleted here. Nothing of {them} is sent, and the recorder deletes {them} as "
              "soon as it can.")
    return 0


def _waits_unread(unread: OSError) -> str:
    return (f"{paths.refused(unread)}. This recording waits until it can be read, and the others "
            "are sent without it.")


def _run(args: argparse.Namespace) -> int:
    """The recorder, the upload loop, the reader and the look for a newer JobOS in one program,
    until it is told to end.

    The recorder has the main thread, because it is the one that takes the signals. It records
    only while this computer is paired and not paused, so the program may be started before
    either and left running. When the recorder fails, the program ends with it: one line says
    what failed, and the traceback is in the recorder's log. Settings that alone keep the
    recorder from starting end the program with a status of their own
    (`supervisor.SETTINGS_REFUSED`), and whatever else keeps it from starting with 1.
    """
    from jobos.client.recorder import AlreadyRunning, modules, supervisor

    dirs = paths.prepare(paths.dirs())
    logfile.replace_missing(dirs.state / "client.log")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    own_files.close_to_others(dirs)
    settings = supervisor.settings_path()
    try:
        cfg = supervisor.load_config(settings)
    except (OSError, ValueError) as error:
        print(f"jobos: cannot read {settings}: {error}", file=sys.stderr)
        return supervisor.SETTINGS_REFUSED
    reason = supervisor.cannot_start(cfg)
    if reason:
        print(f"jobos: {reason} ({settings})", file=sys.stderr)
        # An ffmpeg that is not found may be there at the next start.
        return supervisor.SETTINGS_REFUSED if supervisor.cannot_start(cfg, ffmpeg=False) else 1

    try:
        recorder = supervisor.Ring(cfg)
    except AlreadyRunning as refused:
        print(f"jobos: {refused}", file=sys.stderr)
        return 1
    except modules.Unusable as unusable:
        print(f"jobos: {unusable} ({settings})", file=sys.stderr)
        return 1
    except Exception as error:
        print(f"jobos: {supervisor.failure(cfg, 'the recorder could not start', error)}",
              file=sys.stderr)
        return 1
    recorder.wake = lambda: run.ask_for_a_pass(dirs)
    recorder.settings = settings
    stop, broken = threading.Event(), []

    def deliver() -> None:
        try:
            run.upload_until(stop, dirs)
        except BaseException:
            # Recording on without delivering would fill the ring unseen. End the program
            # instead, so that whoever started it sees it end and can start it again.
            run.log.exception("the upload loop ended; the recorder stops with it")
            broken.append(True)
            recorder.failed = recorder.stop_flag = True

    uploader = threading.Thread(target=deliver, name="uploader", daemon=True)
    uploader.start()
    reader = reader_run.start(stop, dirs)
    newer.start(stop, dirs)
    try:
        # The recorder writes to its log, so without this a terminal shows nothing at all.
        print("The recorder runs until it is stopped: with `jobos client stop`, or with Ctrl-C "
              "here.\n`jobos client status` says what it is doing.", flush=True)
        code = recorder.run()
    except AlreadyRunning as refused:
        # It waited for its ring, and another one is at work in it by now (`Ring.follow`).
        print(f"jobos: {refused}", file=sys.stderr)
        return 1
    except Exception as error:
        # A recorder that ended this way may not have closed its files, so what it wrote
        # last is not delivered now. It stays in the ring for the next start.
        print(f"jobos: {supervisor.failure(cfg, 'the recorder failed', error)}", file=sys.stderr)
        return 1
    finally:
        # Asked before the threads are waited for: whoever keeps the ring while this recorder ends
        # (`run.ring_kept`) does not wait for as long as they can take.
        kept = run.ring_is_kept(dirs)
        stop.set()
        uploader.join(30)
        reader.join(reader_run.END_SECONDS)
    if broken:
        return 1
    if code:
        print(f"jobos: the recorder ended with status {code}. Its log may say why: "
              f"{cfg['log_path']}", file=sys.stderr)
    if kept:
        run.log.info("the ring is kept as it is, so the last recordings stay in it")
        return code
    # The recorder has closed its files. Without this pass the last minutes it recorded
    # would stay here until the next start.
    try:
        last = run.deliver_the_rest(dirs)
        if last is not None and last.sent:
            run.log.info("%s", run.sent(last))
    except (Unreachable, Refused, OSError) as error:
        run.log.warning("the last recordings stay in the ring until the next start: %s", error)
    return code


STOP_SECONDS = 30
"""How long `jobos client stop` waits for the recorder to close its files."""


def _stop(args: argparse.Namespace) -> int:
    dirs = paths.dirs()
    deadline = time.monotonic() + STOP_SECONDS
    if _system() == "win32":
        # Windows has no signal one program can send another. The recorder waits on a named
        # event instead, which exists for as long as the recorder runs. The name is that of
        # its ring, so the recorder of another copy of JobOS in the session is not asked. It is
        # looked up once, because the recorder's note of it is gone before the program ends.
        from jobos.client.recorder import windows

        ring = pairing.recorder_root(dirs)
        found = False
        while windows.request_stop(ring):
            found = True
            if time.monotonic() >= deadline:
                break
            time.sleep(0.5)
        still = found and windows.request_stop(ring)
    else:
        from jobos.client.recorder import supervisor

        process = _recorder(dirs)
        found = still = process is not None
        if found:
            # That process is waited for, and not looked up anew: a recorder that ends has no note
            # any more, by which it is found where the settings name another ring by now.
            # One that Ctrl-Z has stopped in its terminal takes the signal only when it goes on.
            pid, started = process
            with contextlib.suppress(ProcessLookupError):       # it has ended by now
                os.kill(pid, signal.SIGCONT)
                os.kill(pid, signal.SIGTERM)
            while (still := supervisor.process_start(pid) == started) \
                    and time.monotonic() < deadline:
                time.sleep(0.25)
    if not found:
        print("No recorder runs on this computer.")
        return 0
    if still:
        print(f"jobos: the recorder did not end within {STOP_SECONDS} seconds", file=sys.stderr)
        return 1
    print("The recorder has ended.")
    return 0


def _programs_gone(runs: bool) -> str:
    """Which of the programs that the recorder starts are missing, as a sentence for the status, and
    what that means for a recorder that `runs`. What it has started before goes on where the file of
    the program is gone, so nothing else tells of it. Empty where none is missing, and where the
    recorder's settings cannot be read."""
    from jobos import connect
    from jobos.client.recorder import needs, supervisor

    try:
        gone = needs.programs_gone(supervisor.load_config(supervisor.settings_path()), _system())
    except (OSError, ValueError):
        return ""
    if not gone:
        return ""
    are, them = ("is", "it") if len(gone) == 1 else ("are", "them")
    goes_on = "It can go on with what runs already, and not after its next start. " if runs else ""
    return (f"The recorder needs {connect._in_a_row(gone, 'and')}, which {are} missing here. "
            f"{goes_on}`jobos client check` says how to get {them}.")


def _check(args: argparse.Namespace) -> int:
    from jobos.client.recorder import needs, supervisor

    settings = supervisor.settings_path()
    try:
        cfg = supervisor.load_config(settings)
    except (OSError, ValueError) as error:
        print(f"jobos: cannot read {settings}: {error}", file=sys.stderr)
        return 1
    found = needs.check(cfg, _system())
    for need in found:
        print(need.line())
    said, missing = needs.verdict(cfg, found)
    print(said)
    if line := needs.one_line(found, _system()):
        print(f"{needs.above(found, line, _system())}\n\n    {line}")
    elif needs.fetches(found):
        print(own_ffmpeg.BY_THE_SETUP)
    return 1 if missing else 0


def _modules(args: argparse.Namespace) -> int:
    """List what the setting `capture` can name, each on a line of its own: its name, where it
    comes from, `chosen` on the one that the settings name, and why the recorder cannot use
    that one or why a name is not used. Only the settings file is read, and nothing is
    written. Where what a package registers could not be read, the others are listed and the
    command fails."""
    from jobos.client.recorder import modules, supervisor

    settings = supervisor.settings_path()
    try:
        cfg = supervisor.load_config(settings)
    except (OSError, ValueError) as error:
        print(f"jobos: cannot read {settings}: {error}", file=sys.stderr)
        return 1
    found = modules.listed(cfg)
    if args.json:
        print(json.dumps(found, indent=2))
    else:
        wide = {column: max(len(line[column]) for line in found)
                for column in ("name", "source")}
        for line in found:
            print(f"{line['name']:{wide['name']}}   {line['source']:{wide['source']}}   "
                  f"{'chosen' if line['chosen'] else '':6}   {line['says'] or ''}".rstrip())
        if not any(line["chosen"] for line in found):
            # The settings name what is not registered.
            print(f"{modules.refused(cfg)}.")
    if modules.unread():
        # The list may be short of a module.
        print(f"jobos: {modules.unread()}.", file=sys.stderr)
        return 1
    return 0


ALLOW = "jobos client allow"
"""The command that has the system asked."""

ALLOW_SECONDS = 300.0
"""How long `jobos client allow` waits for the person's answer to the desktop's question."""


def _system() -> str:
    return sys.platform


def _at_a_terminal() -> bool:
    """Whether somebody can be waited for: the input is a terminal. The tool with which an agent
    runs a command gives it none as a rule, and ends it after a few minutes."""
    return sys.stdin is not None and sys.stdin.isatty()


def _allow_command(args: argparse.Namespace) -> int:
    """`jobos client allow`, which a Ctrl-C ends with one sentence. `jobos setup` asks through
    `_allow` itself. A Ctrl-C ends that one too, with a sentence of its own, but not while macOS is
    asked: there it ends the wait alone (`_allow_macos`). Without a terminal the setup waits for the
    answers all the same, because the steps after it need them."""
    args.waits = _at_a_terminal()
    try:
        return _allow(args)
    except KeyboardInterrupt:
        return _left()


def _left() -> int:
    """Say that the person left the wait for their answer with Ctrl-C. Returns the status of
    the command."""
    print()         # below the sign that the terminal wrote for the Ctrl-C
    print("jobos: this command waits no longer. A question of macOS that stands on the screen can "
          "still be answered, and a recorder that runs begins to record a few seconds after the "
          f"last answer. {MACOS_GOES_ON.format(ALLOW)} {NO_RESTART}"
          if _system() == "darwin" else
          "jobos: nobody waits for your answer any more. `jobos client allow` asks again.",
          file=sys.stderr)
    return 1


_EACH = ("If the desktop asks which screens to share, choose each one that is to be recorded and "
         "allow it.")
CHOOSE = {"runs": _EACH,
          "waits": f"{_EACH} Until your next login one of them is recorded, and all of them after "
                   "it."}
"""What a person is told to choose in the desktop's dialog where several screens can be recorded, by
how it stands with the extension of GNOME (`gnome_extension.state`)."""


def _allow(args: argparse.Namespace) -> int:
    """Have the person give what the system wants before a program may see the screen.

    On Wayland that is the desktop's dialog for sharing a screen, which the recorder opens
    when it is asked to through a file in its state directory; it answers in `capture.json`.
    macOS asks about the helper application, which runs the recorder that starts at login. X11
    and Windows let a program record without asking, but Windows has a switch for the microphone,
    which only the person can turn on. What the capture module of a package needs is not known
    here, so nothing is asked where the settings name one. Nor is anything asked where they say
    `none`: no capture module is there to read the request.
    """
    from jobos.client.recorder import gnome_extension, modules, needs, supervisor

    dirs = paths.prepare(paths.dirs())
    system = _system()
    if system == "win32":
        from jobos.client.recorder import windows

        # Asked anew, because a recorder that is paused or does not run says nothing of it.
        print("Nothing to allow: Windows lets a program record the screen and the sound without "
              "asking." if windows.microphone_allowed() else
              "Windows does not let desktop apps use the microphone, so your own voice is not "
              "recorded. Switch it on in Settings, under Privacy & security, Microphone. The "
              "screen and the sound that the computer plays are recorded without it.")
        return 0
    try:
        cfg = supervisor.load_config(supervisor.settings_path())
    except (OSError, ValueError) as error:
        print(f"jobos: cannot read {supervisor.settings_path()}: {error}", file=sys.stderr)
        return 1
    if needs.of_a_package(cfg):
        print(f"Nothing is asked: the recorder's settings name {cfg['capture']!r}, a capture "
              "module of a package, and `jobos client allow` asks only for what the modules of "
              "JobOS need.")
        return 0
    if cfg.get("capture") == modules.NONE:
        print("Nothing is asked: the recorder's settings say `\"capture\": \"none\"`, and the "
              "recorder then records what they name without asking the system for anything.")
        return 0
    if system == "darwin":
        return _allow_macos(cfg, getattr(args, "waits", True), getattr(args, "then", ""),
                            getattr(args, "again", ALLOW))

    # Whether it runs, and the command that starts it, are what `jobos client status` says.
    status = _read(pairing.recorder_dir(dirs) / "status.json")
    if not describe.runs(status, time.time(), _held(dirs)):
        start = describe.START_AT_LOGIN if _starts_at_login() else describe.START
        print("jobos: the recorder is not running, and it is the recorder that asks the "
              f"desktop. {start}", file=sys.stderr)
        return 1
    if status.get("ring_away"):
        print("jobos: the recorder does not ask the desktop while its ring is not found. "
              f"{status['ring_away']}", file=sys.stderr)
        return 1
    state = Path(cfg["state_dir"])
    # Asked before the request is there: the desktop can take seconds for it, and a person who
    # leaves in that time leaves no request behind.
    choose = (CHOOSE.get(gnome_extension.state())
              or dialog.for_allow(getattr(args, "explained", False)))
    request, asked = state / "allow-screen.request", secrets.token_hex(8)
    try:
        files.write_json(request, {"id": asked}, private=True)
        print(choose, flush=True)
        deadline = time.monotonic() + ALLOW_SECONDS
        while time.monotonic() < deadline:
            answer = _read(state / "capture.json")
            if answer.get("consent_request") == asked:
                return _answered(answer)
            time.sleep(0.2)
    finally:
        # Withdrawn if it was not answered, so that no dialog opens once nobody waits for it.
        # The recorder removes a request it has answered by itself.
        if _read(request).get("id") == asked:
            files.remove(request)
    print(f"jobos: no answer within {int(ALLOW_SECONDS)} seconds. The request is withdrawn; "
          "`jobos client allow` asks again.", file=sys.stderr)
    return 1


def _answered(answer: dict) -> int:
    """Say what the recorder answered to a request of `_allow`, which is the whole of its
    `capture.json`. Returns the status of the command.

    `consent` in it is the recorder's own word, and is not shown to the person. Where the
    recorder names an error, that error says why the screen is not shared. That can be so with a
    permission as well, which the recorder keeps for the next time it opens the share.
    """
    consent = answer.get("consent")
    if consent == "granted" and (answer.get("portal") == "open" or not answer.get("error")):
        print("The desktop shares the screen with the recorder, and will not ask again "
              "unless the share is ended.")
        return 0
    if consent == "not_needed":
        print("Nothing to allow: on X11 a program can record the screen without asking.")
        return 0
    why = answer.get("error")
    if not why and consent == "denied":
        why = ("the desktop's question was closed or refused. `jobos client allow` asks "
               "again.")
    elif not why and consent == "needed":
        why = "the desktop has to ask you first. `jobos client allow` has it ask."
    if why:
        print(f"jobos: the screen is not shared: {why}", file=sys.stderr)
    else:
        print("jobos: the screen is not shared, and the recorder did not say why. `jobos "
              "client status` says how it stands.", file=sys.stderr)
    return 1


MACOS_MICROPHONE = "for the microphone (choose Allow)"
MACOS_SCREEN = (
    "for the screen (choose Open System Settings, turn JobOS on in the list there and give the "
    "password of the account). Where macOS does not ask about the screen, as after a Deny, the "
    "list is open already: turn JobOS on in it. Two more windows can follow, and either can lie on "
    "top of the other. Where macOS says that JobOS \"is requesting to bypass the system private "
    "window picker\", choose Allow. Where it says that JobOS \"may not be able to record the "
    "contents of your screen until it is quit\", choose Later, because JobOS needs no new start")
"""The questions of macOS about the application, each with its answer. The application asks for the
screen once the microphone is answered. macOS shows that question a single time, and from then on
the application opens the list itself. No command hears which of the two came, so the words are true
of both. The two windows after that come as macOS likes: it offers to quit the application once the
password is given, and asks about the window picker once the recorder starts. Both have a button
that is wrong for them, so they are told apart by their own words, which are those of macOS 27. The
password is that of the account at the Mac."""

MICROPHONE_NOT_ASKED = (
    "macOS does not ask about the microphone again after a Don't Allow. So that your voice is "
    "recorded as well, turn JobOS on in System Settings, under Privacy & Security, Microphone, and "
    "choose Later where macOS then offers to quit JobOS")
"""What stands behind the question about the screen in the place of the one that does not come.
Quit & Reopen would end the icon too, and with it the question about the notifications, if that is
open: macOS takes this for a no."""

MACOS_ASKS = "macOS asks about the application JobOS now, for what it may not do yet: {}."
MACOS_WAITS = "JobOS waits for your answers, for five minutes at most."
MACOS_TELLS_NO_DENY = ("macOS does not tell it when you choose Deny for the screen: press Ctrl-C "
                       "here then, and {}.")
"""How long somebody is waited for (`macos.ANSWER_SECONDS`), and what ends the wait after a Deny. Of
the microphone macOS tells the application a no at once. Of the screen it says the same after a Deny
as before an answer: the application may not record it."""

NO_RESTART = ("Do not restart the Mac before macOS has been answered: a restart while it asks "
              "about the microphone counts as Don't Allow, and it does not ask about that again.")
"""The end of whatever a command says last while that question can stand on the screen
(`_no_restart`)."""

MACOS_GOES_ON = (
    "To allow the screen, run `{}` at the Mac. macOS asks about it only once: after a Deny that "
    "command opens the list in which you turn JobOS on, in System Settings under Privacy & "
    "Security, Screen & System Audio Recording.")
"""What stands behind a wait that ended without the permission for the screen, with the command that
goes on. `MACOS_SCREEN` stands before a wait, where the list opens by itself. Behind one the person
may have chosen Deny a moment ago, and no list is open: the application opens it when it is asked
the next time. No command hears of the Deny, so the words hold after every answer and after none,
and the steps come from the command that they name."""

# macOS lists the application only once it has asked, which the command has it do. The switch of an
# entry that macOS made for another build stands at on, and does nothing for this one. Only without
# the entry does macOS ask again.
MACOS_REFUSES = (
    f"jobos: macOS does not let JobOS record the screen. {MACOS_GOES_ON} Where JobOS is on there "
    "already, that entry belongs to another build of the application: select it, press the minus "
    "sign under the list, and run the command once more.")


MACOS_ASKS_ALONE = ("macOS asks about the application JobOS now, on the screen of this Mac. This "
                    "command has no terminal, so it does not wait for the answers.")

MACOS_ANSWER = ("jobos: somebody at the Mac has to answer: {}. The recording begins by "
                "itself a few seconds after the last answer. `jobos client status` says then "
                "whether the recorder records.")

# The way out where macOS lets JobOS record the screen and not the microphone. Its question stands
# until somebody answers it, and macOS does not ask again once it was refused. A program that runs
# already does not learn of the switch, so the recorder asks macOS anew every few seconds and then
# gives the sound a new program.
MICROPHONE_ASKED = ("macOS's question about it still stands on the screen: choose Allow there. "
                    f"{NO_RESTART}")
MICROPHONE_REFUSED = (
    "macOS does not ask about it again: turn JobOS on in System Settings, under Privacy & "
    "Security, Microphone. Choose Later where macOS then offers to quit JobOS and to open it "
    "again, because that switch is all it takes: within half a minute your voice is recorded as "
    "well.")


def _macos_asks(allowed: dict, waits: bool, then: str = "") -> str:
    """What is said as macOS begins to ask about an application that says this of what it is allowed
    (`macos.allowed`). Where somebody is waited for, a line of its own says how long and what ends
    the wait: it is what stands above the cursor meanwhile. `then` is what comes after a wait that
    the person ends, which is the end of the command where it is empty."""
    if not waits:
        return MACOS_ASKS_ALONE
    wait = [MACOS_WAITS] + [MACOS_TELLS_NO_DENY.format(then or "this command ends")] * (
        not allowed.get("screen"))
    return f"{MACOS_ASKS.format(_open_questions(allowed))}\n{' '.join(wait)}"


def _allow_macos(cfg: dict, waits: bool = True, then: str = "", again: str = ALLOW) -> int:
    """Have macOS ask about the helper application for the settings `cfg`, where it has something to
    ask, and wait for the answers. Without `waits` nobody is waited for then, and the status says
    that it is not allowed yet. A caller that goes on where the person ends the wait with Ctrl-C
    says so with `then` (`_macos_asks`), and hears then what macOS allows, as after an answer.
    `again` is the command that the person runs where the screen is not allowed after that."""
    from jobos.client.recorder import macos

    app = macos.app_program(cfg)
    if not os.path.exists(app):
        print(f"jobos: the helper application is not at {app}. Build it with `jobos client "
              "helper build`.", file=sys.stderr)
        return 1
    if macos.bundle(app) is None:
        print(f"jobos: {app} is not in an application (a directory whose name ends in .app), "
              "and macOS asks about an application only.", file=sys.stderr)
        return 1
    allowed = macos.allowed(app)
    if _is_open(allowed):
        print(_macos_asks(allowed, waits, then), flush=True)
        try:
            macos.ask(app, waits)
        except OSError as error:
            print(f"jobos: macOS did not open the helper application at {macos.bundle(app)}: "
                  f"{error}", file=sys.stderr)
            return 1
        except KeyboardInterrupt:
            if not then:
                raise
            print()         # below the sign that the terminal wrote for the Ctrl-C
        if not waits:
            print(MACOS_ANSWER.format(_open_questions(allowed)) + _no_restart(allowed),
                  file=sys.stderr)
            return 1
        allowed = macos.allowed(app)
    if not _macos_lets(allowed):
        print(MACOS_REFUSES.format(again) + _no_restart(allowed), file=sys.stderr)
        return 1
    return 0


def _is_open(allowed: dict) -> bool:
    """Whether macOS has something to ask about an application that says this of what it is allowed
    (`macos.allowed`). A microphone that was refused is no question any more."""
    return not allowed.get("screen") or allowed.get("microphone") == "unknown"


def _open_questions(allowed: dict) -> str:
    """What macOS has to ask about such an application, each with its answer. Nobody is told of a
    question that does not come. Where the microphone was refused, its switch is named behind
    them."""
    microphone = allowed.get("microphone", "unknown")
    asked = ", ".join([MACOS_MICROPHONE] * (microphone == "unknown")
                      + [MACOS_SCREEN] * (not allowed.get("screen")))
    return f"{asked}. {MICROPHONE_NOT_ASKED}" if microphone == "denied" else asked


def _no_restart(allowed: dict) -> str:
    """`NO_RESTART` behind another sentence, while the microphone of such an application has no
    answer."""
    return f" {NO_RESTART}" if allowed.get("microphone", "unknown") == "unknown" else ""


def _macos_lets(allowed: dict) -> bool:
    """Whether macOS lets an application that says this of what it is allowed record the screen.
    Where it does, says what macOS allows it."""
    if not allowed.get("screen"):
        return False
    microphone = allowed.get("microphone")
    if microphone != "granted":
        print("macOS lets JobOS record the screen and the sound the Mac plays. The microphone "
              "is not allowed, so your own voice is not recorded. "
              + (MICROPHONE_ASKED if microphone == "unknown" else MICROPHONE_REFUSED))
    else:
        print("macOS lets JobOS record the screen, the sound the Mac plays and the microphone.")
    return True


def _read(path: Path) -> dict:
    """The JSON object in `path`; an empty one when the file is missing or holds anything
    else. These files are replaced by another program while they are read here."""
    try:
        found = files.read_json(path)
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _held(dirs: paths.Dirs) -> bool | None:
    """Whether a recorder holds the ring of this copy of JobOS, as the lock on the ring
    tells: at once, also of a recorder that was ended from outside. None where the lock does
    not tell (`supervisor.claimed`) or cannot be asked. The recorder's status file then
    tells, as it is read where there is no such lock."""
    from jobos.client.recorder import supervisor

    try:
        return supervisor.claimed(pairing.recorder_dir(dirs))
    except OSError:
        return None


def _recorder_pid(dirs: paths.Dirs) -> int | None:
    """The number of the process that `_recorder` finds."""
    found = _recorder(dirs)
    return None if found is None else found[0]


def _recorder(dirs: paths.Dirs) -> tuple[int, str] | None:
    """The process that the recorder's status file names, by its number and its start
    (`supervisor.process_start`), if it is still that recorder.

    A status file outlives a recorder that was killed, and its number may by then belong to
    another program, which must not be sent a signal. So the recorder writes down when its
    process started, and the process that has the number now is asked the same: a number is
    given out again, a number with its start is not.
    """
    from jobos.client.recorder import supervisor

    status = _read(pairing.recorder_dir(dirs) / "status.json")
    pid, started = status.get("pid"), status.get("started")
    if not isinstance(pid, int) or pid <= 1 or not isinstance(started, str) or not started:
        return None
    return (pid, started) if supervisor.process_start(pid) == started else None


def _job(known: pairing.Pairing) -> str:
    return str(known.job.get("name") or known.job.get("slug") or "its job")


_size = describe.size
