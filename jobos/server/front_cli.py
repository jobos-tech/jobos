"""`jobos server front`: for how long each application was in front of a job's recorded computers in
a stretch of time, and with `--app` the windows of one, each with its time and its title.

Like the other managing commands it works on the server's records directly and needs no server that
runs. With `--json` it prints what the owner's request of the same name answers
(`jobos.server.front_api`). A stretch and a computer are named as for `jobos server activity`, by
the clock of the job, and the last line says whose clock that is. Without a stretch it is about
today.

A title can be anything, as can the name of an application. Both are printed the way `tasks_cli`
prints the words of a chat, so that nothing in them drives the terminal.
"""

from __future__ import annotations

import argparse
import time

from jobos.server import clock, front, front_api, tasks_cli, text_cli, text_search

TIME = "%H:%M:%S"


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the command to `jobos server`. `guarded` turns what the records refuse into one line on
    the terminal, as it does for the other commands."""
    shown = actions.add_parser(
        "front", help="show which applications were in front of the recorded computers",
        description="Show for how long each application was in front of a job's recorded computers "
                    "in a stretch of time, and how often it came there. While something was open "
                    "that is not recorded, the computer notes \"left out\" and not what it was.")
    shown.add_argument("job")
    text_cli._name_a_stretch(shown, "today")
    shown.add_argument("--app", metavar="NAME",
                       help="list the windows of the applications that have NAME in their name, "
                            "whatever its case: each with its time and its title")
    shown.add_argument("--json", action="store_true")
    shown.set_defaults(run=guarded(_front), refuse=shown.error)


def _front(args: argparse.Namespace) -> int:
    now = int(time.time())
    with tasks_cli._records(args.job) as store:
        by = clock.of(store, args.job)
        if args.last is args.begin is args.day is args.end is None:
            args.day = str(by.date(now))
        first, last = text_cli._stretch(args, now, by)
        clients = text_cli._asked_for(store, args)
        if args.json:
            return text_cli._print(front_api.found(store, args.job, first, last, clients, args.app))
        windows = front_api.found(store, args.job, first, last, clients)["windows"]
        names = text_cli._names(store, args.job)
        computers = sorted((names[client.id], pairings) for client, pairings
                           in text_search._computers(store, args.job, clients))
    if not computers:
        tasks_cli._say(text_cli._nobody(args.job))
        return 0
    wanted = windows if args.app is None else front_api.named(windows, args.app)
    whole = (first, last) == by.day(by.date(first))
    when = str(by.date(first)) if whole else by.span(first, last)
    days = by.date(first) != by.date(last - 1)
    blocks = []
    for name, pairings in computers:
        noted, its = ([window for window in some if window["client"] in pairings]
                      for some in (windows, wanted))
        if not noted:
            blocks.append([f"{name}, {when}: nothing is noted of its windows."])
        elif args.app is None:
            blocks.append([f"{name}, {when}:", *_applications(its)])
        elif not its:
            blocks.append([f"{name}, {when}: no application with \"{tasks_cli._line(args.app)}\" "
                           "in its name was in front."])
        else:
            blocks += ([f"{name}, {_called(app)}, {when}:", *_windows(its, app, days, by)]
                       for app in sorted({window["name"] for window in its}))
    for number, block in enumerate(blocks):
        for line in [""] * (number > 0) + block:
            tasks_cli._say(line)
    if windows and args.app is None:
        tasks_cli._say("`--app NAME` lists the windows of one application.")
    tasks_cli._say_whose(by)
    return 0


def _applications(windows: list[dict]) -> list[str]:
    """A line for each application, the one that was in front for longest first, and one for what
    was left out behind them. An application came to the front once for as long as its windows
    follow each other."""
    sums: dict[str | None, tuple[float, int]] = {}
    for window in front.joined(windows, "name"):
        seconds, times = sums.get(window["name"], (0, 0))
        sums[window["name"]] = seconds + window["until"] - window["start"], times + 1
    rows = [("left out" if name is None else _called(name), _lasting(seconds),
             "once" if times == 1 else f"{times} times")
            for name, (seconds, times) in sorted(
                sums.items(), key=lambda one: (one[0] is None, -one[1][0], one[0]))]
    wide, long = (max(len(row[column]) for row in rows) for column in (0, 1))
    return [f"  {name:{wide}}  {lasting:>{long}}  {'' if number else 'in front '}{often}"
            for number, (name, lasting, often) in enumerate(rows)]


def _windows(windows: list[dict], app: str, days: bool, by: clock.Clock) -> list[str]:
    """A line for each window of an application: from when to when it was in front, with the day
    where the stretch has several, and its title where one is kept."""
    found = []
    for window in windows:
        if window["name"] == app:
            start, until = window["start"], window["until"]
            when = (by.span(start, until) if days else
                    f"{by.written(start, TIME)} to {by.written(until, TIME)}")
            found.append(f"  {when}  {tasks_cli._line(window['title'] or '')}".rstrip())
    return found


def _called(name: str) -> str:
    return tasks_cli._line(name) or "not named"


def _lasting(seconds: float) -> str:
    """How long something was in front: to the minute, and below one to the second."""
    whole = max(1, round(seconds))
    if whole < 60:
        return f"{whole} s"
    hours, minutes = divmod((whole + 30) // 60, 60)
    return f"{hours} h {minutes} min" if hours else f"{minutes} min"
