"""`jobos server changes`: what was changed on the page, by a command or by a program, read from the
server's records.

Like the other managing commands it works on the records directly and does not need the server to be
running. `jobos.server.changes` says what leaves a line there. The name in a line is printed the way
`tasks_cli` prints a name: a later JobOS can have written it, and nothing in it drives the terminal.
"""

from __future__ import annotations

import argparse
import json

from jobos import paths
from jobos.server import clock, run, tasks_cli
from jobos.server.changes import GIVEN, MOST, WHAT
from jobos.server.store import Store


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the command to `jobos server`. `guarded` turns what the records refuse into one line on
    the terminal, as it does for the other commands."""
    changes = actions.add_parser(
        "changes", help="list what was changed on the page, by a command or by a program",
        description="List what was changed, the newest first: when, by which way, and what. The "
                    "way is page for the page, command for a command in a terminal, program for a "
                    "program that holds the owner token, as the agent's tools do, bot for a button "
                    "of the job's bot in Telegram, and server for the end of something that was "
                    "asked for.")
    changes.add_argument("job", nargs="?",
                         help="only what was changed of this job (default: of every job)")
    changes.add_argument("--limit", type=int, default=GIVEN, metavar="N",
                         help=f"how many changes to list, from 1 to {MOST} (default: {GIVEN})")
    changes.add_argument("--json", action="store_true")
    changes.set_defaults(run=guarded(_changes))


def _changes(args: argparse.Namespace) -> int:
    if not 1 <= args.limit <= MOST:
        raise ValueError(f"--limit is a whole number from 1 to {MOST}")
    store = Store(run.store_path(paths.prepare(paths.dirs())))
    try:
        # Changes of several jobs have no one job's clock, and are listed by this computer's.
        by = clock.by_zone("", None)
        if args.job is not None:
            store.job(args.job)     # refuses a job that is not there
            by = clock.of(store, args.job)
        lines = store.changes.listed(args.job, args.limit)
    finally:
        store.close()
    if args.json:
        print(json.dumps(lines, indent=2))
        return 0
    if not lines:
        print("Nothing was changed yet." if args.job is None else
              f"Nothing was changed for {args.job} yet.")
        return 0
    wide = max(len(line["job"]) for line in lines)
    for line in lines:
        whose = f"{line['job']:{wide}}  " if args.job is None else ""
        tasks_cli._say(f"{by.written(line['at'])}  {whose}"
                       f"{line['way']:7}  {tasks_cli._line(_said(line))}")
    tasks_cli._say_whose(by)
    return 0


def _said(line: dict) -> str:
    """What was changed, in a sentence. A word that this JobOS does not know stands there itself,
    before the name."""
    sentence = WHAT.get(line["what"])
    return sentence.format(line["name"]) if sentence else f"{line['what']} {line['name']}"
