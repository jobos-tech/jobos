"""The words of `jobos server autopilot JOB` on what is worked at a later time
(`jobos.server.later`): `later`, `now` and `not-needed`, and the time of `work`."""

from __future__ import annotations

import argparse
import json

from jobos.server import clock
from jobos.server.tasks_cli import _asked, _refused, _say, _say_whose, _summary

FORM = "%A %Y-%m-%d %H:%M"
"""How a time is printed that is still to come."""


def add_words(words: argparse._SubParsersAction, guarded, opened) -> None:
    """Add these words to the command, and the time to its word `work`. `opened` and `guarded` are
    those of `jobos.server.workstreams_cli.add_words`."""
    work = words.choices["work"]
    work.add_argument("--at", metavar="TIME", help="not before this time, as in \"2027-01-07 "
                      "09:00\", by the clock of the job")
    work.add_argument("--zone", metavar="ZONE", help="the time zone of that time, as in "
                      "Europe/Berlin, where it is by another clock")
    work.set_defaults(opened=opened)
    listed = words.add_parser("later", help="what your agent works at a later time")
    listed.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                        help="all of it, for a program")
    listed.set_defaults(run=guarded(_list), opened=opened)
    for word, does, about in (("now", _now, "have a task not wait for its time"),
                              ("not-needed", _not_needed, "close a task that is not needed")):
        act = words.add_parser(word, help=about)
        act.add_argument("task", metavar="TASK")
        act.set_defaults(run=guarded(_refused(does)), opened=opened)


def work(args: argparse.Namespace) -> int | None:
    """`work TASK --at TIME`. None where no time is given."""
    if args.at is None and args.zone is None:
        return None
    if args.at is None:
        raise ValueError("--zone is the time zone of --at")
    text = args.at if args.zone is None else f"{args.at} {args.zone}"
    with args.opened(args.job) as pilot:
        made = pilot.store.later.hand_over(args.job, args.number, " ".join(args.words), text,
                                           "command")
        task = pilot.store.tasks.task(args.job, made["task"])
    _say(f"Handed to your agent, as turn {made['turn']}, for {made['says']}, {made['far']}:")
    _say(_summary(task))
    return 0


def _list(args: argparse.Namespace) -> int:
    with args.opened(args.job) as pilot:
        store = pilot.store
        found, by = store.later.told(args.job), clock.of(store, args.job)
        asks = {one["task"]: store.tasks.task(args.job, one["task"])["text"] for one in found}
    if args.json:
        print(json.dumps({"later": found}, indent=2))
        return 0
    if not found:
        _say(f"Nothing in {args.job} waits for a later time.")
        return 0
    _say(f"Later in {args.job}:")
    _say()
    for one in found:
        wants = "" if one["who"] == "you" else ", as your agent wants to look again"
        _say(f"{one['task']:>4}  {by.written(one['at'], FORM)}, {one['far']}{wants}: "
             f"{_asked(asks[one['task']])}")
    _say()
    _say(f"`jobos server autopilot {args.job} now TASK` has one worked without waiting, and "
         "`not-needed TASK` closes it.")
    _say_whose(by)
    return 0


def _now(args: argparse.Namespace) -> int:
    with args.opened(args.job) as pilot:
        turn = pilot.store.later.now(args.job, args.task, "command")
        task = pilot.last_task(args.job, turn)
    _say(f"Task {task} does not wait for its time any more. Your agent works it, as turn {turn}, "
         "as soon as it can.")
    return 0


def _not_needed(args: argparse.Namespace) -> int:
    with args.opened(args.job) as pilot:
        task = pilot.store.tasks.close(args.job, args.task, "dismissed", way="command")
    _say(f"Task {task['id']} is closed: it is not needed.")
    return 0
