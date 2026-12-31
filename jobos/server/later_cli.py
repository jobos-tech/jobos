"""The words of `jobos server autopilot JOB` on what is worked at a later time
(`jobos.server.later`): `later`, `now` and `not-needed`, and the time of `work`. And those on what
repeats (`jobos.server.series`): `repeat` and `repeats`."""

from __future__ import annotations

import argparse
import json

from jobos.server import clock, later
from jobos.server.tasks_cli import _asked, _refused, _say, _say_whose, _summary

FORM = "%A %Y-%m-%d %H:%M"
"""How a time is printed that is still to come."""


def add_words(words: argparse._SubParsersAction, guarded, opened) -> None:
    """Add these words to the command, and the time to its word `work`. `opened` and `guarded` are
    those of `jobos.server.workstreams_cli.add_words`."""
    work = words.choices["work"]
    work.add_argument("--at", metavar="TIME", help="not before this time, as in \"2027-01-07 "
                      "09:00\", by the clock of the job")
    work.add_argument("--zone", "--timezone", metavar="ZONE", help="the time zone of that time, "
                      "as in Europe/Berlin, where it is by another clock")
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
    repeat = words.add_parser("repeat", help="have your agent do something again and again, or "
                              "change or end that")
    repeat.add_argument("words", metavar="TEXT|NUMBER", nargs="+", help="what is to be done, or "
                        "the number of what repeats already")
    repeat.add_argument("--every", metavar="DAYS", help="day, weekday, or days of the week, as in "
                        "monday,thursday")
    repeat.add_argument("--at", metavar="TIME", help="the time of the day, as in 08:00")
    repeat.add_argument("--zone", "--timezone", metavar="ZONE", help="the time zone of that time, "
                        "as in Europe/Berlin, where it is by another clock than that of the job")
    repeat.add_argument("--text", metavar="TEXT", help="another text for that number")
    repeat.add_argument("--end", action="store_true", help="end what repeats under that number")
    repeat.set_defaults(run=guarded(_refused(_repeat)), opened=opened)
    repeats = words.add_parser("repeats", help="what your agent does again and again")
    repeats.add_argument("--json", action="store_true", default=argparse.SUPPRESS,
                         help="all of it, for a program")
    repeats.set_defaults(run=guarded(_repeats), opened=opened)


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


def _repeat(args: argparse.Namespace) -> int:
    # A text that is a number and nothing else would say nothing.
    number = args.words[0] if len(args.words) == 1 and args.words[0].isdigit() else None
    if number is None and (args.end or args.text is not None):
        raise ValueError("--end and --text are for the number of what repeats already, which "
                         f"`jobos server autopilot {args.job} repeats` says")
    if number is None and None in (args.every, args.at):
        raise ValueError("What repeats has its days with --every and its time with --at")
    if args.end and (args.every, args.at, args.zone, args.text) != (None,) * 4:
        raise ValueError("--end stands alone")
    given = {"every": args.every, "at": args.at, "zone": args.zone}
    with args.opened(args.job) as pilot:
        series, by = pilot.store.series, clock.of(pilot.store, args.job)
        if args.end:
            one = series.end(args.job, number, "command")
            _say(f"Number {one['id']} was ended, and does not repeat any more.")
            return 0
        one = series.add(args.job, " ".join(args.words), **given, way="command") \
            if number is None else series.change(args.job, number, "command", args.text, **given)
        now = pilot.store.clock()
    _say(f"Number {one['id']} repeats {one['says']}: {_asked(one['text'])}")
    _say(_ahead(one, by, now))
    _say_whose(by)
    return 0


def _repeats(args: argparse.Namespace) -> int:
    with args.opened(args.job) as pilot:
        found, now = pilot.store.series.told(args.job), pilot.store.clock()
        by = clock.of(pilot.store, args.job)
    if args.json:
        print(json.dumps({"repeats": found}, indent=2))
        return 0
    found = [one for one in found if one["ended"] is None]
    if not found:
        _say(f"Nothing repeats in {args.job}.")
        return 0
    _say(f"What repeats in {args.job}:")
    _say()
    for one in found:
        _say(f"{one['id']:>4}  {one['says']}: {_asked(one['text'])}")
        _say(f"      {_ahead(one, by, now)}")
    _say()
    _say(f"`jobos server autopilot {args.job} repeat NUMBER --end` ends one, and --every, --at, "
         "--zone and --text change it.")
    _say_whose(by)
    return 0


def _ahead(one: dict, by: clock.Clock, now: float) -> str:
    """Which run of a series is ahead."""
    if one["task"] is None:
        return "The next time is not set yet. The server does that while the autopilot is on, " \
               "once the time before it is over."
    if one["next"] is None or one["next"] <= now:
        return f"Task {one['task']} is due, and waits for its turn."
    return (f"Next is task {one['task']}, {by.written(one['next'], FORM)}, "
            f"{later.far(one['next'] - now)}.")
