"""`jobos server ...`: run the server and manage its jobs and clients.

The managing commands work on the server's records directly, so they do not need the server to
be running, and they are for the account that owns the server's files.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import sqlite3
import sys
import time
import webbrowser
from datetime import datetime
from pathlib import Path

from jobos import autostart, files, logfile, paths, ring
from jobos.server import meetings_cli, page, run, running, timeline
from jobos.server import notes_cli
from jobos.server import tasks_cli
from jobos.server.archive import Archive
from jobos.server.store import Store, StoreError, unusable


def add_parser(commands: argparse._SubParsersAction) -> None:
    server = commands.add_parser("server", help="the server: recordings and jobs")
    actions = server.add_subparsers(dest="action", metavar="ACTION", required=True)

    start = actions.add_parser("run", help="run the server until it is stopped")
    start.add_argument("--listen", metavar="HOST:PORT",
                       help=f"address to listen on (default {run.DEFAULT_LISTEN})")
    start.set_defaults(run=_run)
    running.add_parser(actions)
    autostart.add_parser(actions, "server")

    job = actions.add_parser("job", help="add or list jobs")
    job_actions = job.add_subparsers(dest="job_action", metavar="ACTION", required=True)
    add = job_actions.add_parser("add", help="add a job")
    add.add_argument("slug", help="short name: lower-case letters, digits, hyphens")
    add.add_argument("--name", help="the name to show (default: the short name)")
    add.set_defaults(run=_job_add)
    listing = job_actions.add_parser("list", help="list the jobs")
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(run=_job_list)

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
    recorded.add_argument("job")
    recorded.add_argument("--json", action="store_true")
    recorded.set_defaults(run=_timeline)

    frame = actions.add_parser("frame", help="save the screen of a job at a moment as a picture")
    frame.add_argument("job")
    frame.add_argument("--at", metavar="WHEN",
                       help="the moment: 2026-03-14T10:17:30 in this computer's time, or seconds "
                            "since 1970 (default: the start of the newest recording)")
    frame.add_argument("--client", metavar="COMPUTER",
                       help="which computer, by its name or its identifier, when several "
                            "recorded at that moment")
    frame.add_argument("--width", type=int, help="scale the picture to this many pixels across")
    frame.add_argument("-o", "--output", metavar="FILE", help="where to write the JPEG")
    frame.set_defaults(run=_frame)

    meetings_cli.add_parsers(actions, _guarded)
    notes_cli.add_parsers(actions, _guarded)
    tasks_cli.add_parsers(actions, _guarded)

    shown = actions.add_parser("page", help="show a job's days of recording in a browser on "
                                            "this computer")
    shown.add_argument("--open", action="store_true",
                       help="open the page in this computer's browser")
    shown.set_defaults(run=_page)


def _store() -> Store:
    return Store(run.store_path(paths.prepare(paths.dirs())))


def _guarded(function):
    """Print what the records refuse, and what SQLite fails on, as one line instead of a
    traceback."""
    def command(args: argparse.Namespace) -> int:
        try:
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
        return 0
    now = time.time()
    for client in clients:
        if client.ended_at is not None:
            how = "left" if client.ended_at == client.left_at else "revoked"
            seen = f"ended {_local(client.ended_at):%Y-%m-%d} ({how})"
        elif client.seen_at is None:
            seen = "never reported"
        else:
            seen = f"reported {_ago(now - client.seen_at)} ago"
        print(f"{client.id}  {client.job:16} {client.system:8} {client.name:24} {seen}")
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


@_guarded
def _timeline(args: argparse.Namespace) -> int:
    store = _store()
    try:
        store.job(args.job)
        stretches = timeline.stretches(store, args.job)
        names = {client.id: client.name for client in store.clients()}
    finally:
        store.close()
    if args.json:
        print(json.dumps(stretches, indent=2))
        return 0
    if not stretches:
        print(f"Nothing is recorded for {args.job} yet.")
        return 0
    for stretch in stretches:
        start, end = _local(stretch["start"]), _local(stretch["end"])
        until = "%H:%M:%S" if start.date() == end.date() else "%Y-%m-%d %H:%M:%S"
        print(f"{start:%Y-%m-%d %H:%M:%S} to {end.strftime(until)}"
              f"  {names.get(stretch['client'], stretch['client']):24}"
              f" {_pictures(stretch)},"
              f" {_megabytes(stretch['audio_bytes'])} sound")
    return 0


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
            at = _moment(args.at)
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
    name = f"{args.job}-{_local(at):%Y%m%dT%H%M%S}.jpg"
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
    print(f"{target}  ({_local(at):%Y-%m-%d %H:%M:%S})")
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
    """Seconds since 1970 for a moment given as that number or as a date and time. A time
    without an offset is this computer's own time."""
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return int(datetime.fromisoformat(text).astimezone().timestamp())
    except ValueError:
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


@_guarded
def _page(args: argparse.Namespace) -> int:
    """Print the address that signs a browser in to the page of the running server, and
    with `--open` hand it to this computer's browser. `jobos.server.page` says what the
    ticket in that address is."""
    dirs = paths.dirs()
    found = running.find(dirs)
    if found is None:
        raise ValueError("no server runs on this computer; start it with: jobos server run")
    address = page.address(running.reach(found.get("host")), found["port"],
                           run.owner_token(dirs))
    once = "within two minutes. It signs one browser in, once"
    if not args.open:
        print(f"Open this address in a browser on this computer {once}:")
    elif webbrowser.open(address):
        print("The page opens in this computer's browser. If none appears, open this address "
              f"yourself {once}:")
    else:
        print(f"No browser could be started. Open this address in one on this computer {once}:")
    print()
    print(f"    {address}")
    return 0
