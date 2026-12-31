"""The words of `jobos server autopilot JOB` on the workstreams of the job: `workstreams`, `move`,
`finish`, `reopen` and `rename` (`jobos.server.workstreams`), and the line on its workstream that
`jobos server task` prints.

A title and the sentence on what a workstream covers are an agent's words, made of what others
wrote. They are printed as `jobos.server.tasks_cli` prints such words."""

from __future__ import annotations

import argparse
import json

from jobos.server import clock
from jobos.server.tasks_cli import _line, _say, _say_whose, _when

NEWEST = 10
"""How many of the tasks of a workstream are named, the newest."""

KNOWS = 3
"""How many conversations are named beside a reply, of those from which its chat has tasks."""


def add_words(words: argparse._SubParsersAction, guarded, opened) -> None:
    """Add these words to the command. `opened` gives the autopilot in the server's records, for a
    job that there is, and `guarded` is that of `jobos.server.autopilot_cli.add_parsers`."""
    def word(name: str, does, **about) -> argparse.ArgumentParser:
        parser = words.add_parser(name, **about)
        parser.set_defaults(run=guarded(does), opened=opened)
        return parser

    listed = word("workstreams", _list, help="the matters that the tasks belong to",
                  description="List the workstreams of the job. Each is one matter, and your agent "
                              "works its tasks in one chat.")
    listed.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="all of them, for a program")
    move = word("move", _move, help="put a task into another workstream",
                description="Put a task into a workstream. That holds, whatever your agent says of "
                            "it, and the next turn of the task is worked in the chat of that one.")
    move.add_argument("task", metavar="TASK")
    move.add_argument("to", metavar="WORKSTREAM", help="its number or its title, `new` for another "
                      "one, or `alone` for a chat of its own")
    move.add_argument("title", metavar="TITLE", nargs="?", help="behind `new`, what it is called")
    for name, does, about in (
            ("finish", _finish, "say that a workstream is finished"),
            ("reopen", _reopen, "open a finished workstream again"),
            ("rename", _rename, "give a workstream another title")):
        word(name, does, help=about).add_argument(
            "workstream", metavar="WORKSTREAM", help="its number or its title")
    words.choices["rename"].add_argument("title", metavar="TITLE")


def _list(args: argparse.Namespace) -> int:
    with args.opened(args.job) as pilot:
        found, by = pilot.store.workstreams.told(args.job), clock.of(pilot.store, args.job)
    if args.json:
        print(json.dumps({"workstreams": found}, indent=2))
        return 0
    found = [one for one in found if one["title"]]      # of the others the words went
    if not found:
        _say(f"{args.job} has no workstream. Your agent begins one with a task that you hand to "
             "it, where that belongs to a matter that will bring more of them.")
        return 0
    _say(f"Workstreams of {args.job}:")
    _say()
    for one in sorted(found, key=lambda one: one["state"] != "open"):
        title = f"{one['id']:>4}  {_line(one['title'])}"
        if one["state"] != "open":
            _say(f"{title}, finished on {_when(one['finished'], by)}")
            continue
        _say(title)
        if one["covers"]:
            _say(f"      {_line(one['covers'])}")
        _say(f"      Its last task was on {_when(one['last'], by)}. {_tasks(one['tasks'])}"
             if one["tasks"] else "      It has no task.")
    _say()
    first = next((one["id"] for one in found if one["state"] == "open"), found[0]["id"])
    _say(f"`jobos server autopilot {args.job} move TASK {first}` puts a task into one of them. In "
         "the place of the number, `new \"TITLE\"` begins another one and `alone` gives the task a "
         "chat of its own.")
    _say_whose(by)
    return 0


def _tasks(numbers: list[int]) -> str:
    more = len(numbers) - NEWEST
    return (f"Task{'s' if len(numbers) > 1 else ''}: {', '.join(map(str, numbers[:NEWEST]))}"
            f"{f' and {more} more' if more > 0 else ''}.")


def _move(args: argparse.Namespace) -> int:
    new = args.to == "new"
    if new and args.title is None:
        raise ValueError("`new` needs a title: what the workstream is called")
    if not new and args.title is not None:
        raise ValueError("a title stands behind `new` alone")
    with args.opened(args.job) as pilot:
        place = pilot.store.workstreams.move(
            args.job, args.task, args.title if new else None if args.to == "alone" else args.to,
            "command", new=new)
    where = "has a chat of its own" if place["workstream"] is None else \
        f"is in workstream {place['workstream']}, {_line(place['title'])}"
    _say(f"Task {args.task} {where}." if str(place["task"]) == args.task else
         f"Task {args.task} is part of task {place['task']}, and that {where}.")
    return 0


def _finish(args: argparse.Namespace) -> int:
    with args.opened(args.job) as pilot:
        one = pilot.store.workstreams.finish(args.job, args.workstream, "command")
    _say(f"Workstream {one['id']}, {_line(one['title'])}, is finished. A task that belongs to it "
         "opens it again.")
    return 0


def _reopen(args: argparse.Namespace) -> int:
    with args.opened(args.job) as pilot:
        one = pilot.store.workstreams.reopen(args.job, args.workstream, "command")
    _say(f"Workstream {one['id']}, {_line(one['title'])}, is open.")
    return 0


def _rename(args: argparse.Namespace) -> int:
    with args.opened(args.job) as pilot:
        one = pilot.store.workstreams.rename(args.job, args.workstream, args.title, "command")
    _say(f"Workstream {one['id']} is called {_line(one['title'])}.")
    return 0


# At a task

SAYS = {"you": "You put it there.", "past": "It stays where the message was before.",
        "agent": "Your agent put it there", "nobody": "Your agent was asked twice and did not say."}
"""Who has given a task its place, by the words of `workstreams`."""

ALONE = {**SAYS, "you": "You said so.", "agent": "Your agent said so"}
"""The same of a task that has a chat of its own."""


def say_knows(place: dict | None) -> None:
    """Print beside a reply from which other conversations the chat has tasks that wrote it. Nothing
    where it has none."""
    titles = place["knows"] if place else []
    if titles:
        named = [f'"{_line(title)}"' if title else "a chat without a title" for title in titles]
        if len(named) > KNOWS:
            named[KNOWS:] = [f"{len(named) - KNOWS} more"]
        _say("Your agent wrote this in a chat that also has tasks from "
             f"{' and '.join(filter(None, (', '.join(named[:-1]), named[-1])))}. Look that nothing "
             "of them is in it before you send it.")


def say_place(place: dict | None) -> None:
    """Print where a task is worked, as `Workstreams.shown` has it. Nothing where that has none."""
    if place is None:
        return
    if place["who"] is None:
        _say("Workstream: none yet. Your agent is asked once you hand the task to it.")
        return
    alone = place["workstream"] is None
    says = (ALONE if alone else SAYS)[place["who"]]
    if place["who"] == "agent":
        says += f": \"{_line(place['reason'])}\"" if place["reason"] else "."
    _say("Workstream: " + ("none, it has a chat of its own" if alone else
                           f"{place['workstream']}, {_line(place['title'])}") + f". {says}")
