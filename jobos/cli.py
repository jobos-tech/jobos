"""The `jobos` command."""

from __future__ import annotations

import argparse

from jobos import __version__


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="jobos",
        description="Records the work on a job and keeps it, per job, for an agent to use.",
    )
    parser.add_argument("--version", action="version", version=f"jobos {__version__}")
    parser.add_subparsers(dest="command", metavar="COMMAND")
    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    run = getattr(args, "run", None)
    if run is None:
        parser.print_help()
        return 2
    return run(args)
