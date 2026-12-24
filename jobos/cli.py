"""The `jobos` command."""

from __future__ import annotations

import argparse
import json

from jobos import __version__, paths


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jobos",
        description="Records the work on a job and keeps it, per job, for an agent to use.",
    )
    parser.add_argument("--version", action="version", version=f"jobos {__version__}")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND")

    from jobos import hermes
    from jobos.client import cli as client_cli
    from jobos.server import cli as server_cli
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
    run = getattr(args, "run", None)
    if run is None:
        parser.print_help()
        return 2
    return run(args)
