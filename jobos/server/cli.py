"""`jobos server ...`: run the server and manage its jobs and clients.

The managing commands work on the server's records directly, so they do not need the server to
be running, and they are for the account that owns the server's files.
"""

from __future__ import annotations

import argparse
import json
import logging
import sys
import time

from jobos import paths
from jobos.server import run
from jobos.server.store import Store, StoreError


def add_parser(commands: argparse._SubParsersAction) -> None:
    server = commands.add_parser("server", help="the server: recordings and jobs")
    actions = server.add_subparsers(dest="action", metavar="ACTION", required=True)

    start = actions.add_parser("run", help="run the server until it is stopped")
    start.add_argument("--listen", metavar="HOST:PORT",
                       help=f"address to listen on (default {run.DEFAULT_LISTEN})")
    start.set_defaults(run=_run)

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


def _store() -> Store:
    return Store(run.store_path(paths.prepare(paths.dirs())))


def _guarded(function):
    """Print what the records refuse as one line instead of a traceback."""
    def command(args: argparse.Namespace) -> int:
        try:
            return function(args)
        except (StoreError, ValueError) as error:
            print(f"jobos: {error}", file=sys.stderr)
            return 1
    return command


@_guarded
def _run(args: argparse.Namespace) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    return run.serve(paths.prepare(paths.dirs()), listen=args.listen)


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
    url = (args.url or run.client_url(dirs)).rstrip("/")
    command = f"jobos client join {url} {code}"
    if args.json:
        print(json.dumps({"code": code, "url": url, "command": command, "job": args.job}))
    else:
        print(f"On the computer that records for {args.job}, within 15 minutes, run:")
        print()
        print(f"    {command}")
    return 0


@_guarded
def _clients(args: argparse.Namespace) -> int:
    store = _store()
    try:
        clients = store.clients()
    finally:
        store.close()
    if args.json:
        print(json.dumps([vars(client) for client in clients], indent=2))
        return 0
    if not clients:
        print("No computer is paired. Make a pairing code with: jobos server invite JOB")
        return 0
    now = time.time()
    for client in clients:
        if client.revoked_at is not None:
            seen = "revoked"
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


def _ago(seconds: float) -> str:
    seconds = max(0, int(seconds))
    for size, unit in ((86400, "d"), (3600, "h"), (60, "min")):
        if seconds >= size:
            return f"{seconds // size} {unit}"
    return f"{seconds} s"
