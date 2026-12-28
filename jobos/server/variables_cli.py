"""`jobos server env`: the environment variables of a job (`jobos.server.variables`), read from the
server's records.

Like the other managing commands these work on the records directly and do not need the server to be
running. What an environment gives, and the sentence of what is refused, are those of `Variables`.
Only `get` prints a value.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys

from jobos import paths
from jobos.server import run
from jobos.server.store import Store
from jobos.server.variables import DEFAULT

UNSETTLED = ("A value that was replaced or removed can still be read in the files of the records, "
             "because another program had them open. JobOS tries again at the next change of a "
             "value, at the next deletion and when the server next starts.")


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the commands to `jobos server`. `guarded` turns what the records refuse into one line on
    the terminal, as it does for the other commands."""
    env = actions.add_parser("env", help="the environment variables of a job: the passwords, keys "
                                         "and addresses that its tools read")
    env_actions = env.add_subparsers(dest="env_action", metavar="ACTION", required=True)

    listing = env_actions.add_parser(
        "list", help="list the variables of each environment of a job, without their values")
    listing.add_argument("job")
    listing.add_argument("environment", nargs="?", metavar="ENVIRONMENT",
                         help="list what a tool gets that asks for this environment, and which "
                              "environment each variable comes from")
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(run=guarded(_list))

    get = env_actions.add_parser("get", help="print the value that a tool gets for a name")
    get.add_argument("job")
    get.add_argument("name", metavar="NAME")
    _environment(get)
    get.set_defaults(run=guarded(_get))


def _environment(command: argparse.ArgumentParser) -> None:
    command.add_argument("--env", metavar="ENVIRONMENT", default=DEFAULT,
                         help=f"the environment, such as dev or prod (default: {DEFAULT})")


@contextlib.contextmanager
def _records(job: str):
    """The server's records, for one command about a job that exists."""
    store = Store(run.store_path(paths.prepare(paths.dirs())))
    try:
        store.job(job)
        yield store
    finally:
        store.close()


def _list(args: argparse.Namespace) -> int:
    with _records(args.job) as store:
        if args.environment is None:
            found = {"environments": store.variables.listed(args.job)}
        else:
            found = {"environment": args.environment,
                     "variables": store.variables.listed_for(args.job, args.environment)}
        found["unsettled"] = store.unsettled()
    if args.json:
        print(json.dumps(found, indent=2))
        return 0
    if args.environment is None:
        parts = [(f"{_title(one['name'])}, {_counted(one['variables'])}", one["variables"])
                 for one in found["environments"]]
    else:
        asks = "no environment" if args.environment == DEFAULT else args.environment
        parts = [(f"A tool that asks for {asks} gets {_counted(found['variables'])}",
                  found["variables"])]
    every = [one for _, held in parts for one in held]
    names = max((len(_label(one)) for one in every), default=0)
    places = max((len(_title(one["environment"])) for one in every if "environment" in one),
                 default=0)
    for head, held in parts:
        print(head)
        for one in held:
            comes = f"{_title(one['environment']):{places}}  " if "environment" in one else ""
            print(f"  {_label(one):{names}}  {comes}{one['description']}".rstrip())
    if found["unsettled"]:
        print(UNSETTLED)
    return 0


def _title(environment: str) -> str:
    """The name of an environment as a list shows it."""
    return "Default" if environment == DEFAULT else environment


def _label(variable: dict) -> str:
    return variable["name"] + (" (empty)" if variable["empty"] else "")


def _counted(held: list) -> str:
    return f"{len(held) or 'no'} variable{'' if len(held) == 1 else 's'}"


def _get(args: argparse.Namespace) -> int:
    with _records(args.job) as store:
        value = store.variables.asked_one(args.job, args.env, args.name)
    _write(value + "\n")
    return 0


def _write(text: str) -> None:
    """Print `text` in UTF-8 with the ends of its lines as they are, whatever the output is. A
    program that reads it gets the same bytes on every system, also where Python opened the output
    in an encoding that lacks a character, or would write two signs for a line feed."""
    sys.stdout.flush()
    sys.stdout.buffer.write(text.encode("utf-8"))
    sys.stdout.buffer.flush()
