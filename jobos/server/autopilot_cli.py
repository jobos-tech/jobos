"""`jobos server autopilot`: whether a job's agent works the tasks that the person hands to it, how
far it goes and where (`jobos.server.autopilot`).

Like the other managing commands it works on the records directly and does not need the server to be
running. The switch, the instructions and the folder are set here and nowhere else: behind them
stands an agent with a terminal, and neither the page nor a messenger opens the way to that.

What other people and the agent wrote is printed as `jobos.server.tasks_cli` prints it: as text on
its own lines, with every control character written out.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os

from jobos import paths
from jobos.server import notes_cli, run
from jobos.server.store import Store
from jobos.server.tasks_cli import _quote, _say

NAMES = {"instructions": "the instructions", "folder": "the folder"}


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the command to `jobos server`. `guarded` turns what the records refuse into one line on
    the terminal, as it does for the other commands."""
    pilot = actions.add_parser(
        "autopilot", help="have a job's agent work the tasks that you hand to it",
        description="Have your own Hermes agent work the tasks of a job that you hand to it, in "
                    "chats of its own and with all of its tools. It is off until you switch it "
                    "on, and that needs your instructions and a folder. Without a word behind the "
                    "job the command says how it stands.")
    pilot.add_argument("job")
    _settings(pilot, None)
    pilot.add_argument("--json", action="store_true", help="how it stands, for a program")
    pilot.set_defaults(run=guarded(_stands))
    words = pilot.add_subparsers(metavar="WORD")
    for word, about in (("on", "give the tasks that you hand over to your agent"),
                        ("off", "give it no other one. What it is at goes on to its end")):
        switch = words.add_parser(word, help=about)
        # What stands before the word is kept, because these have no value where they are left out.
        _settings(switch, argparse.SUPPRESS)
        switch.set_defaults(run=guarded(_switch), on=word == "on")


def _settings(parser: argparse.ArgumentParser, default: object) -> None:
    how = parser.add_mutually_exclusive_group()
    how.add_argument("--instructions", metavar="TEXT", default=default,
                     help="how far your agent goes without you, in your own words to it")
    how.add_argument("--instructions-file", metavar="FILE", default=default,
                     help="the same from a file, or from the standard input with -")
    parser.add_argument("--folder", metavar="PATH", default=default,
                        help="the folder in which your agent works in these chats")


@contextlib.contextmanager
def _pilot(job: str):
    """The autopilot in the server's records, for one command about a job that exists."""
    store = Store(run.store_path(paths.prepare(paths.dirs())))
    try:
        store.job(job)
        yield store.autopilot
    finally:
        store.close()


def _asked(args: argparse.Namespace) -> dict[str, str]:
    """What the options set. A folder is kept whole, because the server is started elsewhere."""
    asked = {}
    if args.instructions is not None:
        asked["instructions"] = args.instructions
    if args.instructions_file is not None:
        asked["instructions"] = notes_cli._text(args.instructions_file)
    if args.folder is not None:
        asked["folder"] = os.path.abspath(os.path.expanduser(args.folder))
    return asked


def _set(pilot, job: str, **asked) -> list[str]:
    """Set these, and print which of them differ now. -> their names."""
    before, after = pilot.settings(job), pilot.set(job, **asked)
    differ = [name for name in after if before[name] != after[name]]
    if said := ", ".join(NAMES[name] for name in NAMES if name in differ):
        _say(f"Set for {job}: {said}.")
    return differ


def _switch(args: argparse.Namespace) -> int:
    with _pilot(args.job) as pilot:
        turned = "on" in _set(pilot, args.job, on=args.on, **_asked(args))
        folder = pilot.settings(args.job)["folder"]
        has = [turn["state"] for turn in pilot.told(args.job)["working"]]
    if not turned:
        _say(f"The autopilot of {args.job} is {'on' if args.on else 'off'} already.")
    elif args.on:
        _say(f"The autopilot of {args.job} is on. Your agent works the tasks that you hand to it, "
             f"with all of its tools, in {folder}. Whoever can open your page of JobOS can give "
             "your agent work now.")
    else:
        _say(f"The autopilot of {args.job} is off. No task is given to your agent any more."
             f"{_goes_on(len(has) - has.count('waits'), has.count('waits'))}")
    return 0


def _goes_on(at_work: int, waits: int) -> str:
    """What becomes of the turns that there are when the switch is turned off."""
    said = []
    if at_work:
        said.append("the one that it is at goes on to its end" if at_work == 1 else
                    f"the {at_work} that it is at go on to their end")
    if waits:
        said.append("the one that waits begins when it is on again" if waits == 1 else
                    f"the {waits} that wait begin when it is on again")
    text = ", and ".join(said)
    return f" {text[0].upper()}{text[1:]}." if text else ""


def _stands(args: argparse.Namespace) -> int:
    asked = _asked(args)
    with _pilot(args.job) as pilot:
        if asked:
            if args.json:
                raise ValueError("--json says how it stands, and sets nothing")
            if not _set(pilot, args.job, **asked):
                _say(f"Nothing to change for {args.job}: it is all set so.")
            return 0
        kept, told = pilot.settings(args.job), pilot.told(args.job)
    if args.json:
        print(json.dumps({**kept, **told}, indent=2))
        return 0
    command = f"`jobos server autopilot {args.job}"
    _say(f"The autopilot of {args.job} is on. Your agent works the tasks that you hand to it."
         if kept["on"] else f"The autopilot of {args.job} is off.")
    _say()
    if kept["instructions"]:
        _say("Instructions:")
        _quote(kept["instructions"])
    else:
        _say(f"Instructions: none. {command} --instructions TEXT` sets them.")
    _say(f"Folder: {kept['folder']}" if kept["folder"] else
         f"Folder: none. {command} --folder PATH` sets it.")
    if not kept["on"]:
        _say()
        _say(f"With both, {command} on` switches it on: your own Hermes agent then works the tasks "
             "that you hand to it, in chats of its own and with all of its tools.")
    return 0
