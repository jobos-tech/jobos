"""The `jobos` command."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path

from jobos import __version__, paths


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jobos",
        description="Records the work on a job and keeps it, per job, for an agent to use.",
    )
    parser.add_argument("--version", action="version", version=f"jobos {__version__}")
    parser.add_argument("--home", metavar="DIR",
                        help="keep the files of this run under DIR, as the variable JOBOS_HOME "
                             "does: a second, separate copy of JobOS on one account")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")

    from jobos import hermes, setup
    from jobos.client import cli as client_cli
    from jobos.server import cli as server_cli
    setup.add_parser(commands)
    server_cli.add_parser(commands)
    client_cli.add_parser(commands)
    hermes.add_parser(commands)

    show = commands.add_parser("paths", help="show where JobOS keeps its files")
    show.add_argument("--json", action="store_true", help="print the directories as JSON")
    show.set_defaults(run=_paths)
    return parser


def _paths(args: argparse.Namespace) -> int:
    found = paths.dirs()
    named = {"config": str(found.config), "data": str(found.data), "state": str(found.state)}
    if args.json:
        print(json.dumps(named, indent=2))
    else:
        for name, where in named.items():
            print(f"{name:7} {where}")
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    if args.home:
        # Through the environment, so that the programs this run starts use the same files.
        # Absolute, because they need not start in this directory.
        os.environ["JOBOS_HOME"] = str(Path(args.home).expanduser().absolute())
    run = getattr(args, "run", None)
    if run is None:
        parser.print_help()
        return 2
    return run(args)
