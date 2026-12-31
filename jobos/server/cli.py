"""`jobos server ...`: run the server and manage its jobs and clients.

The managing commands work on the server's records directly, so they do not need the server to
be running, and they are for the account that owns the server's files. `jobos server delete` is
the exception: a deletion has to end a transcript that is being made and to keep the search for
meetings from its work, which only the running server can.
"""

from __future__ import annotations

import argparse
import calendar
import http.client
import json
import logging
import os
import re
import sqlite3
import sys
import time
from datetime import date, datetime, timedelta
from pathlib import Path
from urllib.parse import quote

from jobos import autostart, files, logfile, own_files, paths, ring
from jobos.server import (clock, deletion, engines, meetings, meetings_cli, page, run, running,
                          timeline)
from jobos.server import notes_cli
from jobos.server import tasks_cli
from jobos.server import text_cli
from jobos.server import changes_cli
from jobos.server import usage_cli
from jobos.server import reads_cli
from jobos.server import statements_cli
from jobos.server import work_cli
from jobos.server import job_cli
from jobos.server import variables_cli
from jobos.server import downloads_cli
from jobos.server import drafts_cli
from jobos.server import bot_cli
from jobos.server import work
from jobos.server import front_cli
from jobos.server import autopilot_cli
from jobos.server import front_delete
from jobos.server import hermes_turn
from jobos.server import calendar_cli
from jobos.server import which_job
from jobos.server.archive import MIN_FREE_GB, Archive, numbers
from jobos.server.store import UNREADABLE, Client, Store, StoreError, unusable


def add_parser(commands: argparse._SubParsersAction) -> None:
    server = commands.add_parser("server", help="the server: recordings and jobs")
    actions = server.add_subparsers(dest="action", metavar="ACTION", required=True)

    start = actions.add_parser("run", help="run the server until it is stopped")
    start.add_argument("--listen", metavar="HOST:PORT",
                       help=f"address to listen on (default {run.DEFAULT_LISTEN})")
    start.set_defaults(run=_run)
    running.add_parser(actions)
    autostart.add_parser(actions, "server")

    job = actions.add_parser("job", help="add or list jobs, and set what belongs to one")
    job_actions = job.add_subparsers(dest="job_action", metavar="ACTION", required=True)
    add = job_actions.add_parser("add", help="add a job")
    add.add_argument("slug", help="short name: lower-case letters, digits, hyphens")
    add.add_argument("--name", help="the name to show (default: the short name)")
    add.set_defaults(run=_job_add)
    listing = job_actions.add_parser("list", help="list the jobs")
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(run=_job_list)
    job_cli.add_parsers(job_actions, _guarded)
    variables_cli.add_parsers(actions, _guarded)

    invite = actions.add_parser("invite", help="make a pairing code for a work computer")
    invite.add_argument("job", help="the job that computer records for")
    invite.add_argument("--url", help="the server's address as the work computer reaches it")
    invite.add_argument("--json", action="store_true")
    invite.set_defaults(run=_invite)

    clients = actions.add_parser("clients", help="list the paired computers")
    clients.add_argument("--json", action="store_true")
    clients.set_defaults(run=_clients)

    revoke = actions.add_parser("revoke", help="end a computer's pairing")
    revoke.add_argument("client", help="the client's identifier, as `jobos server clients` shows")
    revoke.set_defaults(run=_revoke)

    recorded = actions.add_parser("timeline", help="show when a job was recorded")
    which_job.may_be_left_out(recorded)
    recorded.add_argument("--json", action="store_true")
    recorded.set_defaults(run=_timeline)

    frame = actions.add_parser("frame", help="save the screen of a job at a moment as a picture")
    which_job.may_be_left_out(frame)
    frame.add_argument("--at", metavar="WHEN",
                       help="the moment: 2026-03-14T10:17:30 in the job's time, or with an offset "
                            "as in 2026-03-14T10:17+00:00, or seconds since 1970; 10:17 alone is "
                            "one of today; with a fraction, as in 2026-03-14T10:17:30.204, the "
                            "exact moment of a picture whose words were read (default: the start "
                            "of the newest recording)")
    frame.add_argument("--client", metavar="COMPUTER",
                       help="which computer, by its name or its identifier, when several "
                            "recorded at that moment")
    frame.add_argument("--width", type=int, help="scale the picture to this many pixels across")
    frame.add_argument("-o", "--output", metavar="FILE", help="where to write the JPEG")
    frame.set_defaults(run=_frame)

    delete = actions.add_parser(
        "delete", help="delete what was recorded for a job in a stretch of time",
        description="Delete what was recorded for a job in a stretch of time. It shows what "
                    "goes and asks first.")
    delete.add_argument("job")
    stretch = delete.add_mutually_exclusive_group()
    stretch.add_argument("--last", metavar="DURATION",
                         help="the stretch from this long ago to now, such as 15m, 90s or 2h")
    stretch.add_argument("--from", dest="begin", metavar="MOMENT",
                         help="the stretch from this moment on, given as for "
                              "`jobos server frame --at`: in the job's time, or with an offset "
                              "as in 2026-03-14T10:17+00:00")
    stretch.add_argument("--day", help="a day such as 2026-03-14, today or yesterday; of today, "
                                       "what was recorded so far")
    delete.add_argument("--to", dest="end", metavar="MOMENT",
                        help="with --from: where the stretch ends, in the job's time, or with an "
                             "offset as in 2026-03-14T10:17+00:00 (default: now)")
    delete.add_argument("--client", metavar="COMPUTER",
                        help="only what this computer recorded, by its name or its identifier")
    delete.add_argument("--app", metavar="NAME",
                        help="only the recordings in which this application was in front, by its "
                             "name or a part of it that no other has; without a stretch, all of "
                             "them")
    delete.add_argument("--keep-notes", action="store_true",
                        help="keep the records that were written of the meetings of that time, and "
                             "the statements from them")
    delete.add_argument("--day-notes", action="store_true",
                        help="also delete the records of the days that the stretch lies in")
    delete.add_argument("--yes", action="store_true", help="delete without asking")
    delete.set_defaults(run=_delete, refuse=delete.error)

    listed = actions.add_parser("deletions", help="list what was deleted of a job, when and at "
                                                  "whose word")
    which_job.may_be_left_out(listed)
    listed.add_argument("--json", action="store_true")
    listed.set_defaults(run=_deletions)

    meetings_cli.add_parsers(actions, _guarded)
    notes_cli.add_parsers(actions, _guarded)
    tasks_cli.add_parsers(actions, _guarded)
    text_cli.add_parsers(actions, _guarded)
    changes_cli.add_parsers(actions, _guarded)
    usage_cli.add_parsers(actions, _guarded)
    reads_cli.add_parsers(actions, _guarded)
    statements_cli.add_parsers(actions, _guarded)
    downloads_cli.add_parsers(actions, _guarded)
    drafts_cli.add_parsers(actions, _guarded)
    work_cli.add_parsers(actions, _guarded)
    front_cli.add_parsers(actions, _guarded)
    calendar_cli.add_parsers(actions, _guarded)
    bot_cli.add_parsers(actions, _guarded)
    autopilot_cli.add_parsers(actions, _guarded)

    shown = actions.add_parser("page", help="show a job's days of recording in a browser on "
                                            "this computer")
    shown.add_argument("--open", action="store_true",
                       help="open the page in this computer's browser")
    shown.add_argument("--read-only", action="store_true",
                       help="sign the browser in to look only, so that nothing can be changed "
                            "with it")
    shown.set_defaults(run=_page)
    shown.mistaken = _names_a_job


def _store() -> Store:
    return Store(run.store_path(paths.prepare(paths.dirs())))


def _guarded(function):
    """Have a command begin with the job that it is for by its short name, however it was typed
    (`which_job`). Print what the records refuse, and what SQLite fails on, as one line instead of a
    traceback."""
    def command(args: argparse.Namespace) -> int:
        try:
            which_job.settle(args)
            return function(args)
        except (StoreError, timeline.TimelineError, ValueError) as error:
            print(f"jobos: {error}", file=sys.stderr)
            return 1
        except sqlite3.Error as error:
            # The records were open and SQLite failed on them since: the disk is full, or
            # the file was taken away. The line is the one for records that do not open.
            print(f"jobos: {unusable(run.store_path(paths.dirs()), error)}", file=sys.stderr)
            return 1
    return command


@_guarded
def _run(args: argparse.Namespace) -> int:
    dirs = paths.prepare(paths.dirs())
    logfile.replace_missing(dirs.state / "server.log")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    own_files.close_to_others(dirs)
    return run.serve(dirs, listen=args.listen)


@_guarded
def _job_add(args: argparse.Namespace) -> int:
    store = _store()
    try:
        job = store.add_job(args.slug, args.name)
    finally:
        store.close()
    print(f"Added the job {job['slug']} ({job['name']}).")
    return 0


@_guarded
def _job_list(args: argparse.Namespace) -> int:
    store = _store()
    try:
        jobs = store.jobs()
    finally:
        store.close()
    if args.json:
        print(json.dumps(jobs, indent=2))
    elif not jobs:
        print("No jobs yet. Add one with: jobos server job add NAME")
    else:
        for job in jobs:
            print(f"{job['slug']:20} {job['name']}")
    return 0


@_guarded
def _invite(args: argparse.Namespace) -> int:
    store = _store()
    dirs = paths.dirs()
    try:
        code = store.invite(args.job)
    finally:
        store.close()
    # An address that the person gives is taken as it is, and the settings are not read.
    configured = {} if args.url else run.command_settings(dirs)
    url = (args.url or run.client_url(dirs, configured=configured)).rstrip("/")
    # An address that the person wrote, here or as `url` in the settings, is theirs to know.
    own = args.url or configured.get("url")
    command = f"jobos client join {url} {code}"
    if args.json:
        print(json.dumps({"code": code, "url": url, "command": command, "job": args.job}))
    else:
        print(f"On the computer that records for {args.job}, within 15 minutes, run:")
        print()
        print(f"    {command}")
        if not own and run.reaches_only_this_computer(url):
            # The line of a server that listens on its own computer pairs that computer
            # and no other, and nothing else tells the person who runs it elsewhere.
            print()
            print("This address reaches the server from this computer only: another computer "
                  "needs the server to listen on an address that it can reach, which `listen` "
                  f"and `url` in the settings file {dirs.config / 'server.json'} set.")
    return 0


@_guarded
def _clients(args: argparse.Namespace) -> int:
    store = _store()
    try:
        clients = store.clients()
    finally:
        store.close()
    # The pairings in force come first, then those that have ended. The sort keeps the
    # order of pairing within each.
    clients.sort(key=lambda client: client.ended_at is not None)
    if args.json:
        print(json.dumps([vars(client) for client in clients], indent=2))
        return 0
    if not clients:
        print("No computer is paired. Make a pairing code with: jobos server invite JOB")
    now = time.time()
    for client in clients:
        if client.ended_at is not None:
            how = "left" if client.ended_at == client.left_at else "revoked"
            seen = f"ended {_local(client.ended_at):%Y-%m-%d} ({how})"
        elif client.seen_at is None:
            seen = "never reported"
        else:
            seen = f"reported {_ago(now - client.seen_at)} ago"
            if _is_unreadable(client):
                seen += ", and the report cannot be read"
        print(f"{client.id}  {client.job:16} {client.system:8} {client.name:24} {seen}")
    dirs = paths.dirs()
    reserve = run.command_settings(dirs).get("min_free_gb", MIN_FREE_GB)
    if lack := Archive(dirs.data, reserve).no_room():
        print(f"The server takes no recordings now: {numbers(**lack)}. It goes on by itself when "
              "there is more room.")
    return 0


@_guarded
def _revoke(args: argparse.Namespace) -> int:
    store = _store()
    try:
        client = store.revoke(args.client)
    finally:
        store.close()
    print(f"{client.name} ({client.id}) is no longer paired. It stops recording when it next "
          "reaches the server.")
    return 0


TO_COME = {timeline.COMING: "picture on its way",
           timeline.HELD: "picture still on the computer"}


@_guarded
def _timeline(args: argparse.Namespace) -> int:
    store = _store()
    try:
        store.job(args.job)
        by = clock.of(store, args.job)
        stretches = timeline.stretches(store, args.job)
        clients = store.clients()
        names = {client.id: client.name for client in clients}
        coming = [None if stretch["video_bytes"] or stretch["video_deleted"] else
                  timeline.still_to_come(store, args.job, stretch["start"], [stretch["client"]])
                  for stretch in stretches]
    finally:
        store.close()
    if args.json:
        print(json.dumps(stretches, indent=2))
        return 0
    if not stretches:
        print(f"Nothing is recorded for {args.job} yet.")
        return 0
    for stretch, comes in zip(stretches, coming):
        print(f"{by.span(stretch['start'], stretch['end'])}"
              f"  {names.get(stretch['client'], stretch['client']):24}"
              f" {TO_COME[comes] if comes else _pictures(stretch)},"
              f" {_megabytes(stretch['audio_bytes'])} sound")
    for client in clients:
        if client.job == args.job and client.ended_at is None and _is_unreadable(client):
            print(f"The last report of {client.name} cannot be read, so nothing is said here of "
                  "pictures that are to come from it.")
    if said := by.said():
        print(said)
    return 0


def _is_unreadable(client: Client) -> bool:
    return isinstance(client.status, dict) and bool(client.status.get(UNREADABLE))


def _pictures(stretch: dict) -> str:
    """What the timeline says of the pictures of a stretch: the megabytes that are kept,
    and whether the server has deleted all of its pictures or the older ones."""
    kept = f"{_megabytes(stretch['video_bytes'])} picture"
    if not stretch["video_deleted"]:
        return kept
    if not stretch["video_bytes"]:
        return "picture no longer kept"
    return f"{kept} (older pictures no longer kept)"


@_guarded
def _frame(args: argparse.Namespace) -> int:
    dirs = paths.prepare(paths.dirs())
    store = Store(run.store_path(dirs))
    try:
        store.job(args.job)
        by = clock.of(store, args.job)
        paired = [client for client in store.clients() if client.job == args.job]
        clients = _computer(args.client, paired) if args.client else None
        if args.at is None:
            pictures = store.segments(args.job, track=ring.VIDEO)
            if clients:
                pictures = [segment for segment in pictures if segment["client"] in clients]
            if not pictures:
                raise timeline.TimelineError("no_picture", "nothing is recorded for this job yet")
            newest = max(pictures, key=lambda segment: segment["start"])
            at = newest["start"]
            if clients:
                # Of a computer's pairings, the one with the newest recording is meant,
                # whatever another of them recorded around the same time.
                clients = [newest["client"]]
        else:
            now = time.time()
            typed = clock.on_day(args.at, by.date(now))     # a time without its day is of today
            at = by.moment(typed)
            if at > now and typed != args.at:
                raise clock.to_come(by.date(now), {"--at": args.at})
        try:
            picture = timeline.frame(store, Archive(dirs.data), args.job, at, clients, args.width,
                                     str(run.command_settings(dirs).get("ffmpeg")
                                         or "ffmpeg"))
        except timeline.TimelineError as error:
            if error.code != "several_clients":
                raise
            raise ValueError(_several(error.more["clients"], paired)) from None
    finally:
        store.close()
    # Two pictures of one second are two files, so an exact moment has its thousandths in the name.
    # A time that comes twice has its offset there, without the space and the colon that it is
    # printed with: Windows takes no colon in the name of a file.
    exact = f".{by.at(at).microsecond // 1000:03}" if isinstance(at, float) else ""
    when = by.written(at, f"%Y%m%dT%H%M%S{exact}").replace(" ", "").replace(":", "")
    name = f"{args.job}-{when}.jpg"
    target = Path(args.output or name)
    try:
        # A picture of the screen is recorded content, and may be written anywhere: it is
        # for the account that asked for it, as the recordings are.
        files.write_atomic(target, picture, private=True)
    except OSError as error:
        if os.path.isdir(target):
            raise ValueError(f"{target} is a directory, and -o wants the name of a file, such "
                             f"as {target / name}") from None
        raise ValueError(f"the picture cannot be written to {target}: "
                         f"{error.strerror or error}") from None
    print(f"{target}  ({by.written(at)})")
    if said := by.said():
        print(said)
    return 0


def _computer(named: str, paired: list) -> list[str]:
    """The identifiers of the job's pairings that `named` stands for. `paired` is every
    client the job has had.

    An identifier stands for its one pairing. A name stands for the computer across its
    pairings, the one in force and those that ended (`timeline.computers`). Where two
    computers share the name, only an identifier says which of them is meant.
    """
    if any(client.id == named for client in paired):
        return [named]
    found = [client for client in paired if client.name == named]
    if len(set(timeline.computers(found).values())) > 1:
        raise ValueError(f"more than one computer is named {named}; give the identifier of "
                         f"one: {', '.join(client.id for client in found)}")
    if found:
        return [client.id for client in found]
    names = sorted({client.name for client in paired})
    raise ValueError(f"no computer of this job is named {named}; there "
                     f"{'is' if len(names) == 1 else 'are'}: {', '.join(names) or 'none'}")


def _several(identifiers: list[str], paired: list) -> str:
    """What to say when the pairings `identifiers` all recorded around the moment asked for."""
    names = {client.id: client.name for client in paired}
    shown = [names.get(one, one) for one in identifiers]
    if len(set(shown)) == len(shown):
        return (f"more than one computer was recorded then: {', '.join(shown)}. "
                "Name one with --client.")
    listed = ", ".join(f"{name} ({one})" for one, name in zip(identifiers, shown))
    return ("more than one pairing was recorded then, and their names do not tell them "
            f"apart: {listed}. Give the identifier of one with --client.")


def _moment(text: str) -> int:
    """Whole seconds since 1970 for a moment given as that number or as a date and time, which
    loses its fraction. A time without an offset is this computer's own time. `jobos client delete`
    asks for it, which is about this computer. A time of a job is one by the job's clock
    (`_second`)."""
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return int(datetime.fromisoformat(text).astimezone().timestamp())
    except (ValueError, OSError, OverflowError):
        # The last two are for a time that the system cannot reckon with, as one before the
        # second day of 1970 on Windows.
        raise ValueError(f"not a moment: {text} (try 2026-03-14T10:17:30)") from None


def _local(seconds: float) -> datetime:
    return datetime.fromtimestamp(seconds).astimezone()


def _megabytes(count: int) -> str:
    return f"{count / 1_000_000:.1f} MB"


def _ago(seconds: float) -> str:
    seconds = max(0, int(seconds))
    for size, unit in ((86400, "d"), (3600, "h"), (60, "min")):
        if seconds >= size:
            return f"{seconds // size} {unit}"
    return f"{seconds} s"


def _names_a_job(typed: list[str]) -> str | None:
    """What the page says to somebody who names a job, as the other commands that show recordings
    take one: its line without the job."""
    options = [word for word in typed if word in ("--open", "--read-only")]
    others = [word for word in typed if word not in options]
    if len(others) != 1 or others[0].startswith("-"):
        return None
    line = " ".join(["jobos server page", *options])
    return f"the page has every job, so it takes none (try `{line}`)"


@_guarded
def _page(args: argparse.Namespace) -> int:
    """Print the address that signs a browser in to the page of the running server, and
    with `--open` hand it to this computer's browser. `jobos.server.page` says what the
    ticket in that address is.

    With an address that can change things an agent could say a yes on the page in the person's
    place, so the one that a turn of Hermes is given only looks. With `--open` the page goes to the
    person's own browser, and the address is not told."""
    by_agent = hermes_turn.started_this()
    looks = args.read_only or by_agent and not args.open
    address, opened = page.show(paths.dirs(), looks, browser=args.open)
    if by_agent and args.open:
        line = "jobos server page --open" + " --read-only" * args.read_only
        theirs = f"the person runs `{line}` in a terminal of their own"
        if not opened:
            raise ValueError(f"no browser could be started; {theirs}")
        print(f"The page opens in this computer's browser. If none appears, {theirs}.")
        return 0
    can = ("look for twelve hours and changes nothing" if looks else
           "change what the page offers for twelve hours")
    once = f"within two minutes. It signs one browser in, once, and that browser can {can}"
    if not args.open:
        print(f"Open this address in a browser on this computer {once}:")
    elif opened:
        print("The page opens in this computer's browser. If none appears, open this address "
              f"yourself {once}:")
    else:
        print(f"No browser could be started. Open this address in one on this computer {once}:")
    print()
    print(f"    {address}")
    if not args.open:
        print()
        print("With `--open` the command opens it in this computer's browser itself."
              if looks == args.read_only else
              "Because an agent asked for it, this address only looks: `jobos server page --open` "
              "opens the page on which the person can change things, in this computer's browser.")
    return 0


# Deleting a stretch, which the running server does (`jobos.server.deletion`)

DELETE_SECONDS = 600
"""How long the server has for its answer. A deletion takes well under a second for a day. One of
years removes some hundred thousand files, and one can have to wait for a delivery that arrives
slowly."""


@_guarded
def _delete(args: argparse.Namespace) -> int:
    """Show what a deletion would remove, ask, and have the server carry out what was shown.
    Where more would go by then, the server deletes nothing, and the person is shown and asked
    again. The status is 0 where everything of the stretch is gone.

    The stretch is read by the clock of the job and by no other: where this computer does not know
    that one, only what needs no clock is taken."""
    from jobos.client import deletions as client_deletions
    from jobos.setup import Terminal

    if args.end is not None and args.begin is None:
        args.refuse("--to goes with --from")
    named = not (args.last is args.begin is args.day is None)
    if not named and args.app is None:
        args.refuse("one of the arguments --last --from --day --app is required")
    if args.client == "":
        args.refuse("--client takes the name of a computer of the job; leave the option out to "
                    "delete for the whole job")
    dirs = paths.prepare(paths.dirs())
    store = Store(run.store_path(dirs))
    try:
        store.job(args.job)
        by = clock.of(store, args.job)
        paired = [client for client in store.clients() if client.job == args.job]
    finally:
        store.close()
    now = int(time.time())
    first, last = _asked_stretch(args, now, by, sure=True) if named else (0, now)
    terminal = Terminal()
    if not args.yes and not terminal.interactive():
        raise ValueError("this deletes recordings, and nobody is there to be asked. `--yes` "
                         "deletes them without the question")
    if args.app is not None:
        return front_delete.delete(args, dirs, terminal, first, last)
    asked = {"from": first, "to": last, "keep_notes": args.keep_notes}
    if args.client:
        asked["clients"] = _computer(args.client, paired)

    answer = _would_go(dirs, args, asked)
    while True:
        for line in _planned(answer, args, by, first, last):
            terminal.say(line)
        if args.yes:
            terminal.say("It cannot be undone.")
        elif not _agreed(terminal):
            terminal.say("Nothing was deleted.")
            return 1
        try:
            status, answer = _deletion(dirs, args.job, {
                **asked, "day_notes": _days_that_go(args, answer["plan"]),
                "within": answer["removed"] or {"from": first, "to": last}})
        except KeyboardInterrupt:
            print(file=sys.stderr)      # below the sign that the terminal wrote for the Ctrl-C
            raise ValueError("the command was ended before the server had answered. The server "
                             f"goes on: `jobos server deletions {args.job}` says where it "
                             "stands") from None
        if status == 200:
            break
        terminal.say("By now more would go than you were shown, so nothing was deleted. This is "
                     "what goes now:")
    terminal.say(" ".join(filter(None, [_deleted(answer, by),
                                        _went_whole(answer["removed"], by, first, last)])))
    still = client_deletions.remove_deleted_there(
        dirs, asked.get("clients", [client.id for client in paired]), first, last)
    _refuse_unfinished(answer["unfinished"], args.job, len(still))
    return 0


def _refuse_unfinished(count: int, job: str, here: int = 0) -> None:
    """Say what a deletion has left: so many things at the server, and so many recordings in the
    ring of this computer (`deletions.remove_deleted_there`)."""
    left = []
    if count:
        left.append(f"{_counted(count, 'thing')} could not be removed yet, such as a file that "
                    "another program has open. The server tries it again every hour and when it "
                    f"starts; `jobos server deletions {job}` says when it is done")
    if here:
        one = here == 1
        them = "it" if one else "them"
        left.append(f"{_counted(here, 'recording')} of that time {'is' if one else 'are'} still on "
                    "this computer, such as one that another program has open. "
                    f"{'It goes by itself' if one else 'They go by themselves'} as soon as nobody "
                    f"has {them} open, while the recorder runs, and `jobos client status` names "
                    f"{them} until then")
    if left:
        raise ValueError(". ".join(left))


def _agreed(terminal, question: str = "It cannot be undone. Go on? [y/N]") -> bool:
    try:
        answer = terminal.line(question)
    except (KeyboardInterrupt, EOFError):
        print()
        return False
    return answer.lower() in ("y", "yes")


def _asked_stretch(args: argparse.Namespace, now: int, by: clock.Clock, *, cut: bool = False,
                   sure: bool = False) -> tuple[int, int]:
    """The stretch that the words of `jobos server delete` ask for, in seconds since 1970: its
    first moment, and the one at which it ends. A day and a time are those of the clock `by`.

    Raises `ValueError` for words that name none, and for one that is not over at the moment `now`.
    With `cut` one that has begun by then ends there instead: a question about today can be asked
    before the day is over. With `sure` a day, and a time without an offset, are refused where
    `by` is not the clock of the job's time zone, because this computer does not know its rules
    (`Clock.moment`)."""
    if args.last is not None:
        found = re.fullmatch("([0-9]+)([smh])", args.last)
        if found is None or not int(found[1]):
            raise ValueError(f"not a duration: {args.last} (try 15m, 90s or 2h)")
        return max(0, now - int(found[1]) * {"s": 1, "m": 60, "h": 3600}[found[2]]), now
    if args.day is not None:
        first, last = by.day(_asked_day(args.day, now, by, sure))
        return first, min(last, now)        # of today, what was recorded so far
    # A time without its day is one of today, and at the end one of the day of the beginning.
    today = by.date(now)
    begin = clock.on_day(args.begin, today)
    first = max(0, _second(begin, by, sure))
    if first >= now and begin != args.begin:
        raise clock.to_come(today, {"--from": args.begin, "--to": args.end})
    if first >= now:
        raise ValueError(f"a stretch begins in the past, and {args.begin} is not")
    last = (now if args.end is None else
            _second(clock.on_day(args.end, by.date(first)), by, sure))
    if cut:
        last = min(last, now)
    elif last > now:
        raise ValueError(f"{args.end} is still to come. Without --to a stretch ends now")
    if last <= first:
        raise ValueError("--to has to be later than --from")
    return first, last


def _asked_day(text: str | None, now: int, by: clock.Clock, sure: bool = False) -> date:
    """The day that somebody typed, by the clock `by`, and today where nobody typed one. Raises
    `ValueError` for what is no day and for one that has not begun at the moment `now`. `sure` is
    the one of `_asked_stretch`."""
    today = by.date(now)
    if text is None:
        return today
    day = clock.typed_day(text, today)
    if sure and by.name and not by.known:
        # Which refuses the day as it does a time without an offset. The text is written anew,
        # because a day such as 20260314 is a number of seconds there.
        by.moment(day.isoformat(), sure)
    if day > today:
        raise ValueError(f"{day} is still to come")
    return day


def _second(text: str, by: clock.Clock, sure: bool) -> int:
    """The second that somebody typed for an end of a stretch: seconds since 1970, or a date and
    time, which loses its fraction. `Clock.moment` says how that is read and what is refused."""
    try:
        return int(text)
    except ValueError:
        pass
    try:
        typed = datetime.fromisoformat(text)
    except ValueError:
        raise ValueError(f"not a moment: {text} (try 2026-03-14T10:17:30)") from None
    return by.moment(typed.replace(microsecond=0).isoformat(), sure)


def _deletion(dirs: paths.Dirs, job: str, body: dict) -> tuple[int, dict]:
    """The running server's answer to a request of the owner to delete, or with `dry` in `body`
    to say what would go (`deletion.Deletions.by_owner`): the status 200, or 409 where more would
    go than was confirmed. Whatever else it says, and that there is no server to ask, is raised as
    `ValueError` with a sentence for the person."""
    found = running.find(dirs)
    if found is None:
        raise ValueError("no server runs on this computer, and only a running server deletes: "
                         f"start it with `{autostart.start_with('server')}`")
    host, port, token = running.reach(found.get("host")), found["port"], run.owner_token(dirs)
    connection = running.connected(host, port, token, DELETE_SECONDS)
    if connection is None:
        raise ValueError(running.no_proof(host, port))
    whether = f"`jobos server deletions {job}` says whether it has deleted something"
    try:
        connection.request("POST", f"/v1/owner/jobs/{quote(job, safe='')}/deletions",
                           json.dumps(body), {"Authorization": "Bearer " + token})
        response = connection.getresponse()
        status, answer = response.status, json.loads(response.read())
    except (OSError, http.client.HTTPException, ValueError) as error:
        raise ValueError(f"the server at {host}:{port} gave no answer: "
                         f"{str(error) or type(error).__name__}. "
                         f"{'Nothing was deleted' if body.get('dry') else whether}") from None
    finally:
        connection.close()
    refusal = answer.get("error")
    # A server from before the work had names, or from before replies said what they rest on, says
    # nothing of them. It cannot delete either: this command has brought the records to the form in
    # which that fails (`work.NAMED`, `forgetting.NAMED`).
    if refusal == "not_found" or refusal in (None, "changed") and not (
            {"work", "replies"} <= answer.keys()):
        raise ValueError("the server that runs was started from an older JobOS, which cannot "
                         "delete a stretch. Start it again: with `jobos server autostart on` "
                         "where it starts at login, and otherwise with `jobos server stop` and "
                         "`jobos server run`")
    if status >= 500:
        raise ValueError(f"{answer.get('message')}. {whether}, and the server's log says more")
    if refusal is not None and refusal != "changed":
        raise ValueError(answer.get("message"))
    return status, answer


def _days_that_go(args: argparse.Namespace, plan: dict) -> list[str]:
    """The records of days that go with `--day-notes`, as a plan names them."""
    return [note["id"] for note in plan["day_notes"] if args.day_notes and not note.get("near")]


def _would_go(dirs: paths.Dirs, args: argparse.Namespace, asked: dict) -> dict:
    """What the server says that it would delete with this request. Its first answer says which
    records of days go with the option. What rests on them goes with them, so it is asked again
    with those."""
    answer = _deletion(dirs, args.job, {**asked, "dry": True})[1]
    if of_days := _days_that_go(args, answer["plan"]):
        answer = _deletion(dirs, args.job, {**asked, "day_notes": of_days, "dry": True})[1]
    return answer


def _planned(answer: dict, args: argparse.Namespace, by: clock.Clock, first: int,
             last: int) -> list[str]:
    """What the person is shown before a stretch from `first` to `last` is deleted, line by line:
    the server's plan, what stays, and what is out of reach. This is what the person confirms, so
    every time has its offset, and the last line says whose clock that is.

    The stretch is named as it was asked for. More than that goes, because a recording goes as a
    whole, and how far those reach stands behind it: a recording that lies in that reach and holds
    nothing of the stretch stays."""
    plan, removed = answer["plan"], answer["removed"]
    computer = plan["clients"][0]["name"] if args.client else None
    if removed is None:
        of = f"of {computer} " if computer else ""
        lines = [f"The server has no recording {of}for {args.job} from "
                 f"{by.span(first, last, sure=True)}."]
    else:
        lines = [f"This deletes what {computer or 'was'} recorded for {args.job} from "
                 f"{by.span(first, last, sure=True)}: "
                 f"{_with_words(answer['recordings'], answer['bytes'], plan)}."]
        if removed["from"] < first or removed["to"] > last:
            lines.append("A recording that holds some of that time is deleted as a whole, and any "
                         "other stays. What is deleted reaches from "
                         f"{by.span(removed['from'], removed['to'], sure=True)}.")
    return [*lines, *_of_each_computer(plan["clients"], by), *_with_them(answer, args, by)]


BECOMES = {"changed": "has a new transcript with the words of the recordings that are left",
           "removed": "what is left of it is no meeting, or one with another beginning",
           "either": "what is left of it has a new transcript, where it still is a meeting"}
"""What is said of a meeting that loses recordings, by what the server says `becomes` of it. For
`either` see `front_delete`."""


def _when(meeting: dict, by: clock.Clock) -> str:
    """From when to when a meeting of a plan was. A server that still runs an older JobOS knows no
    more than the time of its recordings."""
    began, ended = meeting.get("began", meeting["start"]), meeting.get("ended", meeting["end"])
    return by.span(began, meetings.until(began, ended), "%H:%M", sure=True)


def _records(notes: list[dict], by: clock.Clock) -> list[str]:
    """The records of meetings that a plan names, line by line, each with the time of its meeting
    where the server gives that. One that still runs an older JobOS does not, and none does for a
    meeting that it does not have any more."""
    if not any("from" in note for note in notes):
        return _columns([(note["id"], note["title"]) for note in notes])
    return _columns([(note["id"], by.span(note["from"], note["to"], "%H:%M", sure=True)
                      if "from" in note else "", note["title"]) for note in notes])


def _with_them(answer: dict, args: argparse.Namespace, by: clock.Clock) -> list[str]:
    """What goes with the recordings of the plan in `answer`, what stays, and what is out of reach,
    line by line."""
    plan, lines = answer["plan"], []
    # A server that still runs an older JobOS names neither these windows nor the promises below,
    # and no downloads, no calendar and no preparations.
    if plan.get("windows"):
        lines.append("The log of the windows of that time is deleted.")
    if weeks := plan.get("calendars"):
        lines.append("What was read of a calendar on the screen at that time is deleted: the "
                     f"week{'' if len(weeks) == 1 else 's'} of {engines._and(weeks)}.")
    if plan.get("preparations"):
        lines.append("What was prepared for these meetings since then can hold words of that time "
                     "and is deleted:")
        lines += _columns([(one["id"], one["title"]) for one in plan["preparations"]])
    if plan.get("downloads"):
        lines.append("These downloads are made from recordings of that time and are deleted:")
        lines += _columns([(str(one["number"]), by.span(one["from"], one["to"], sure=True))
                           for one in plan["downloads"]])
    if plan["meetings"]:
        names = {client["id"]: client["name"] for client in plan["clients"]}
        lines.append("The transcripts of these meetings are deleted:")
        # The server also says `removed` of a meeting whose beginning goes while enough of it is
        # left. The rest is a meeting with another identifier then, and has the words that are left.
        lines += _columns([(meeting["id"], _when(meeting, by), names[meeting["client"]],
                            BECOMES[meeting["becomes"]]) for meeting in plan["meetings"]])
        if args.keep_notes:
            lines.append("What was written about these meetings is kept.")
    if going := plan.get("so_far"):     # which an older server does not name either
        lines.append("The words that were heard in these recordings of "
                     f"{_going_on(len(going))} are deleted.")
    if sure := [note for note in plan["notes"] if not note.get("unsure")]:
        lines.append("These records of the meetings are deleted:")
        lines += _records(sure, by)
    if unsure := [note for note in plan["notes"] if note.get("unsure")]:
        lines.append("JobOS cannot tell any more whether these records of meetings hold words of "
                     "that time, so they are deleted:")
        lines += _records(unsure, by)
    lines += _being_written(answer, by, sure=True)
    if plan["statements"]:
        lines.append("These statements from the meetings are deleted:")
        lines += _columns([(one["id"], tasks_cli._line(one["text"]))
                           for one in plan["statements"]])
    if leaving := plan.get("promises"):
        lines.append(f"{_promises_leave(leaving)}.")
    lines += drafts_cli.losing({**answer, **plan["replies"]}, "this time")
    replies, tasks = plan["replies"]["unnamed"], plan["replies"]["unnamed_tasks"]
    if answer["removed"] is not None and (replies or tasks):
        lines.append(_unnamed(replies, tasks, args.job))
    lines += _of_the_work(plan["work"], args.job)
    within = [note for note in plan["day_notes"] if not note.get("near")]
    around = [note for note in plan["day_notes"] if note.get("near")]
    if within:
        lines.append("These records of days are deleted:" if args.day_notes else
                     "These records of days may mention that time and are kept. `--day-notes` "
                     "deletes them as well:")
        lines += _columns([(note["id"], note["day"], note["title"]) for note in within])
    if around:
        lines.append("These records of the days around it can hold some of that time too, because "
                     "the job's time zone was changed since or is not this computer's. One goes "
                     f"with `jobos server note remove {args.job} ID`:")
        lines += _columns([(note["id"], note["day"], note["title"]) for note in around])
    if plan["copies"]:
        lines.append("These copies of the server's records keep what they hold of that time:")
        lines += _columns([(path,) for path in plan["copies"]])
    return [*lines,
            f"{reads_cli.out_of_reach(plan.get('read') or {})} Pictures that an agent "
            "has looked at and that lie where this server does not look go when that agent next "
            "uses one of its JobOS tools. The facts, the documents, the statements for a day or "
            "from a document and the brief of the job, what was read of its chats and the server's "
            "log, which names a meeting by its first minute, are kept.",
            "A recording of that time that a computer has not delivered yet is turned away when it "
            "comes. It can hold up to five minutes before or after the time you asked for as well.",
            *filter(None, [by.said()])]


def _going_on(count: int) -> str:
    """So many meetings of which nobody has a transcript yet, because they may go on."""
    return f"{'a meeting' if count == 1 else f'{count} meetings'} that may still be going on"


def _promises_leave(numbers: list[int]) -> str:
    """That the promises with these numbers leave the list of tasks, as a part of a sentence."""
    return (f"{_counted(len(numbers), 'promise')} "
            + ("leaves the list of tasks with its statement: " if len(numbers) == 1 else
               "leave the list of tasks with their statements: ")
            + engines._and([str(number) for number in numbers]))


def _unnamed(replies: int, tasks: int, job: str) -> str:
    """What stays of which nobody can tell whether it rests on what goes: so many replies, and what
    was said of so many tasks that have none."""
    said = " and ".join([*([_counted(replies, "reply", "replies")] if replies else []),
                         *([f"what was said of {_counted(tasks, 'task')}"] if tasks else [])])
    stay = ("names nothing that it rests on, and stays" if replies + bool(tasks) == 1 else
            "name nothing that they rest on, and stay")
    return (f"{said[0].upper()}{said[1:]} {stay}. `jobos server drafts {job} --forget all` takes "
            "the words of all replies and what was said of all tasks.")


def _of_each_computer(clients: list[dict], by: clock.Clock) -> list[str]:
    """What each pairing loses, a line for each that loses something."""
    losing = [client for client in clients if client["removed"] is not None]
    lines = _columns([(f"{client['name']} ({client['id']})",
                       by.span(client["removed"]["from"], client["removed"]["to"], sure=True),
                       _recordings(client["recordings"], client["bytes"])
                       + (f", {client['without_end']} without a known end"
                          if client["without_end"] else "")) for client in losing])
    if any(client["without_end"] for client in losing):
        lines.append("A recording without a known end counts to the end of its five minutes.")
    return lines


def _of_the_work(lost: dict, job: str) -> list[str]:
    """What the pieces of work lose, a line for each that loses time or a sentence, and what the
    person can still do about it before."""
    lines, days = [], sorted({day for piece in lost["pieces"] for day, _ in piece["days"]})
    for piece in lost["pieces"]:
        sentences = sum(number == piece["id"] for number, _ in lost["sentences"])
        goes = [_counted(sentences, "sentence")] if sentences else []
        if piece["days"]:
            spent = work.length(sum(minutes for _, minutes in piece["days"]))
            goes.insert(0, f"{spent} of {_weekday(piece['days'][0][0])}" if len(piece["days"]) == 1
                        else f"{spent} on {len(piece['days'])} days")
        if goes:
            rest = ("nothing is left of it, and its title goes" if piece["goes"] else
                    f"it keeps its title and {work.length(piece['left'])}")
            lines.append((str(piece["id"]), tasks_cli._line(piece["title"]),
                          f"{' and '.join(goes)}; {rest}"))
    if lines:
        lines = ["These pieces of work lose time or what was said of it:", *_columns(lines)]
    rested = [str(piece["id"]) for piece in lost["pieces"]
              if piece["rested"] and not piece["goes"]]
    if rested:
        one = len(rested) == 1
        lines.append(f"The title{'' if one else 's'} of {', '.join(rested)} "
                     f"{'was' if one else 'were'} given for time that goes. `jobos server piece "
                     f"set {job} {rested[0] if one else 'NUMBER'} --title \"...\"` changes "
                     f"{'it' if one else 'one'}.")
    if days:
        which = f"--day {days[0]}" if len(days) == 1 else f"--from {days[0]} --to {days[-1]}"
        lines.append("These hours cannot be had back. "
                     f"`jobos server work {job} {which} --csv` prints them.")
    return lines


def _weekday(day: str) -> str:
    """A day as it is printed, `Monday 2026-03-09`."""
    return f"{calendar.day_name[date.fromisoformat(day).weekday()]} {day}"


def _deleted(answer: dict, by: clock.Clock, stretches: int = 1) -> str:
    """What was deleted, as the server counted it, in so many stretches. Where something could not
    be removed yet, only the records have lost it, and that is what is said."""
    begins = "Removed from the records" if answer["unfinished"] else "Deleted"
    # A server that still runs an older JobOS names neither these windows nor a calendar nor the
    # promises.
    log = ["the log of the windows of that time"] if answer["plan"].get("windows") else []
    if answer["plan"].get("calendars"):
        log.append("what was read of a calendar at that time")
    if answer["plan"].get("preparations"):
        log.append("what was prepared for a meeting since then")
    replied = _replies_lost(answer)
    if answer["removed"] is None:
        records = [_counted(answer["notes"], "record")] if answer["notes"] else []
        return f"{begins}: " + "; ".join([
            *log, *records, *replied, "the server had no recording of that time, and turns away "
                                      "what comes of it later."])
    said = [f"{begins}: {_with_words(answer['recordings'], answer['bytes'], answer['plan'])}, "
            f"{f'in {stretches} stretches ' if stretches > 1 else ''}from "
            f"{by.span(answer['removed']['from'], answer['removed']['to'])}",
            *(f"{what} is deleted" for what in log)]
    if answer["meetings"]:
        said.append("1 meeting loses the words of that time" if answer["meetings"] == 1 else
                    f"{answer['meetings']} meetings lose the words of that time")
    if going := len(answer["plan"].get("so_far", ())):
        said.append(f"{_going_on(going)} {'loses' if going == 1 else 'lose'} the words of that "
                    "time")
    unsure = [note["id"] for note in answer["plan"].get("notes", ()) if note.get("unsure")]
    # Each by the time of its meeting where the server gives that (`_records`).
    of = [by.span(note["from"], note["to"], "%H:%M") for note in answer["plan"].get("notes", ())
          if "from" in note and not note.get("unsure")]
    if of:
        said.append(f"the record of the meeting of {of[0]} is deleted" if len(of) == 1 else
                    f"the records of the meetings of {engines._and(of)} are deleted")
    if records := answer["notes"] - len(unsure) - len(of):
        said.append(f"{_counted(records, 'other record' if of else 'record')} "
                    f"{'is' if records == 1 else 'are'} deleted")
    if unsure:
        is_deleted, holds = ("is", "it holds") if len(unsure) == 1 else ("are", "they hold")
        said.append(f"{_counted(len(unsure), 'record')} {is_deleted} deleted because JobOS cannot "
                    f"tell any more whether {holds} words of that time: {engines._and(unsure)}")
    if answer["statements"]:
        said.append(f"{_counted(answer['statements'], 'statement')} "
                    f"{'is' if answer['statements'] == 1 else 'are'} deleted")
    if answer.get("downloads"):
        said.append(f"{_counted(answer['downloads'], 'download')} "
                    f"{'is' if answer['downloads'] == 1 else 'are'} deleted: "
                    + engines._and([str(one["number"]) for one in answer["plan"]["downloads"]]))
    if leaving := answer["plan"].get("promises"):
        said.append(_promises_leave(leaving))
    said += replied
    said += _work_lost(answer["plan"]["work"])
    return " ".join(["; ".join(said) + ".", *_being_written(answer, by)])


def _went_whole(removed: dict | None, by: clock.Clock, first: float, last: float) -> str:
    """How far the recordings that went reach beyond the stretch that was asked for, in the words
    of the command at a recorded computer. Empty where they do not."""
    from jobos.client import describe

    if removed is None:
        return ""
    return describe.went_whole(by.written(removed["from"]) if removed["from"] < first else None,
                               by.written(removed["to"]) if removed["to"] > last else None)


def _being_written(answer: dict, by: clock.Clock, sure: bool = False) -> list[str]:
    """A sentence for each record of a meeting that an agent was writing from words that go."""
    return [f"A record of the meeting of {by.span(one['from'], one['to'], '%H:%M', sure)} was "
            "being written. It is not kept, but its message may still arrive."
            for one in answer.get("being_written", [])]


def _replies_lost(answer: dict) -> list[str]:
    """What the replies and their tasks have lost, each in one part of a sentence."""
    tasks = answer["plan"].get("replies", {}).get("tasks")
    return [*([drafts_cli.words_lost(answer["replies"])] if answer.get("replies") else []),
            *([drafts_cli.said_lost(tasks)] if tasks else [])]


def _work_lost(lost: dict) -> list[str]:
    """What the pieces of work have lost, in one part of a sentence."""
    losing = [piece for piece in lost["pieces"] if piece["days"]]
    gone, one = sum(piece["goes"] for piece in losing), len(losing) == 1
    sentences = _counted(len(lost["sentences"]), "sentence") if lost["sentences"] else ""
    if not losing:
        return [f"{sentences} about the work {'is' if len(lost['sentences']) == 1 else 'are'} "
                "deleted"] if sentences else []
    of = "1 piece of work" if one else f"{len(losing)} pieces of work"
    if gone == len(losing):
        return [f"{of} {'is' if one else 'are'} deleted"]
    loses = " and ".join(filter(None, [work.length(lost["minutes"]), sentences]))
    return [f"{of} {'loses' if one else 'lose'} {loses}"
            + (f", and {gone} of them {'is' if gone == 1 else 'are'} deleted" if gone else "")]


@_guarded
def _deletions(args: argparse.Namespace) -> int:
    store = _store()
    try:
        made = deletion.listed(store, args.job)
        by = clock.of(store, args.job)
        names = {client.id: f"{client.name} ({client.id})" for client in store.clients()}
    finally:
        store.close()
    if args.json:
        print(json.dumps(made, indent=2))
        return 0
    if not made:
        print(f"Nothing was deleted of {args.job}.")
        return 0
    wide = len(str(made[0]["number"]))
    for one in made:
        if one["asked_by"] is not None:
            whose = f"{names[one['asked_by']]} had its recordings"
        elif one["clients"] is None:
            whose = "the owner had all recordings"
        else:
            of = " and ".join(names[client] for client in one["clients"])
            whose = f"the owner had the recordings of {of}"
        print(f"{one['number']:<{wide}}  {by.written(one['asked_at'])}  {whose} "
              f"from {by.span(one['from'], one['to'])} deleted")
        replies = [_counted(one["replies"], "reply", "replies")] if one["replies"] else []
        if one["removed"] is None and one["notes"]:
            said = (f"{', '.join([_counted(one['notes'], 'record'), *replies])}; the server had no "
                    "recording of that time")
        elif one["removed"] is None:
            said = "the server had none of that time"
        else:
            said = ", ".join([
                f"{_recordings(one['recordings'], one['bytes'])} from "
                f"{by.span(one['removed']['from'], one['removed']['to'])}",
                *(_counted(one[key], noun) for key, noun in (
                    ("meetings", "meeting"), ("notes", "record"), ("statements", "statement"),
                    ("downloads", "download")) if one[key]),
                *replies, *([f"{_counted(one['work'], 'piece')} of work"] if one["work"] else [])])
        print(f"{'':{wide}}  {said}")
        if one["unfinished"]:
            print(f"{'':{wide}}  not done: {_counted(one['unfinished'], 'thing')} "
                  f"{'is' if one['unfinished'] == 1 else 'are'} left, which the running server "
                  "tries again every hour")
    if said := by.said():
        print(said)
    return 0


def _counted(count: int, noun: str, many: str | None = None) -> str:
    return f"{count} {noun if count == 1 else many or f'{noun}s'}"


def _recordings(count: int, size: int) -> str:
    return f"{_counted(count, 'recording')} ({_megabytes(size)})"


def _with_words(count: int, size: int, plan: dict) -> str:
    """Recordings that are deleted by this plan, and the words that were read on their screens,
    which go with them. They are not named where none were read. A server that still runs an older
    JobOS does not count them, and then there can be some."""
    if plan.get("with_words") == 0:
        return _recordings(count, size)
    return f"{_recordings(count, size)} and the words read from {'it' if count == 1 else 'them'}"


def _columns(rows: list[tuple[str, ...]]) -> list[str]:
    """Lines of a table, each column as wide as its widest text."""
    wide = [max(map(len, column)) for column in zip(*rows)]
    return ["  " + "  ".join(f"{text:{width}}" for text, width in zip(row, wide)).rstrip()
            for row in rows]
