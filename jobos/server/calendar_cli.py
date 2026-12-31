"""`jobos server calendar`: a week of a job's calendar, as it was read off the screen.

Like the other managing commands it works on the server's records directly and needs no server that
runs. With `--json` it prints what the records say of the week (`calendar_weeks.Weeks.week`).
Without `--week` it is about this week, and on a weekend about the coming one once that was read.

A week that was read, one with nothing in it, one that could not be read and one that nobody has
read are told apart in the first line, and each day says whether the picture showed it. The title of
a meeting can be anything. It is printed as `tasks_cli` prints the words of a chat, so that nothing
in it drives the terminal.
"""

from __future__ import annotations

import argparse
import time
from datetime import date

from jobos.server import calendar_weeks, clock, engines, tasks_cli, text_cli, which_job

TIME, MINUTE = "%H:%M", "%Y-%m-%d %H:%M"


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the command to `jobos server`. `guarded` turns what the records refuse into one line on
    the terminal, as it does for the other commands."""
    shown = actions.add_parser(
        "calendar", help="show a week of a job's calendar as it was read off the screen",
        description="Show a week of a job's calendar. JobOS has no access to the calendar itself: "
                    "an agent of the job reads a picture of the screen on which it stands.")
    which_job.may_be_left_out(shown)
    shown.add_argument("--week", metavar="DAY",
                       help="the week in which this day lies, such as 2026-03-14 (default: this "
                            "week, and on a weekend the coming one once it was read)")
    shown.add_argument("--json", action="store_true")
    shown.set_defaults(run=guarded(_calendar))


def _calendar(args: argparse.Namespace) -> int:
    with tasks_cli._records(args.job) as store:
        by = clock.of(store, args.job)
        week = store.calendar.week(args.job, _day(args.week) if args.week is not None else
                                   store.calendar.current(args.job, time.time()))
        names = text_cli._names(store, args.job)
    if args.json:
        return text_cli._print(week)
    for line in lines(week, by, names.get(week["client"], "a computer of the job")):
        tasks_cli._say(line)
    tasks_cli._say_whose(by)
    return 0


def _day(text: str) -> date:
    try:
        return date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"not a day: {text} (try 2026-03-14)") from None


def lines(week: dict, by: clock.Clock, computer: str) -> list[str]:
    """A week as it is printed. `computer` is the one on whose screen it stood."""
    span = f"from {week['days'][0]['day']} to {week['days'][-1]['day']}"
    failed, shown = week["failed"], any(day["picture"] for day in week["days"])
    if week["state"] == "failed":
        found = [f"The week {span} could not be read off the screen. {_tried(failed, by)}"]
    elif week["state"] == "unread":
        found = [f"Nobody has read the week {span} off the screen yet."]
    else:
        nothing = "Nothing stands in the week" if week["state"] == "empty" else "The week"
        found = [f"{nothing} {span}, as the screen of {computer} showed it at "
                 f"{by.written(week['picture'], MINUTE)}:"]
    if not shown:
        return found
    if week["picture"] is None:
        found.append("The picture of another week shows these days of it:")
    found += _table(week["days"], by)
    found += _hours(week["days"], by)
    found += [f"Not read: {tasks_cli._line(what)}" for what in week["left_out"]]
    if week["moved"]:
        found.append("The time zone of the job was changed since this was read. If the one before "
                     "was wrong, these times are too, until the week is read again.")
    if failed and week["picture"] is not None:
        found.append(f"A later try gave nothing. {_tried(failed, by)}")
    return found


def _tried(failed: dict, by: clock.Clock) -> str:
    return f"{by.written(failed['picture'], MINUTE)}: {tasks_cli._line(failed['reason'])}"


def _table(days: list[dict], by: clock.Clock) -> list[str]:
    """What stands on each day, a line for each entry and for each thing that was left out."""
    rows = []
    for day in days:
        on = [("all day", tasks_cli._line(one["title"])) for one in day["all_day"]]
        on += [(times(one, by), tasks_cli._line(one["title"])) for one in day["meetings"]]
        on += [("not read", tasks_cli._line(what)) for what in day["left_out"]]
        if not on:
            on = [("nothing" if day["picture"] else "not on the picture", "")]
        name = calendar_weeks.weekday(day["day"])
        rows += [(*(("", "") if number else (name, day["day"])), *entry)
                 for number, entry in enumerate(on)]
    return text_cli._cli()._columns(rows)


def times(meeting: dict, by: clock.Clock) -> str:
    """From when to when a meeting is, with the day of its end where that is another one, and its
    begin alone where the end is not known."""
    start, end = meeting["start"], meeting["end"]
    begins = by.written(start, TIME)
    if end is None:
        return begins
    if end == by.day(by.date(start))[1]:
        return f"{begins} to 24:00"
    return f"{begins} to {by.written(end, TIME if by.date(start) == by.date(end) else MINUTE)}"


def hours(day: dict, by: clock.Clock) -> str:
    """Which hours of a day the picture showed, as "07:00 to 20:00", and nothing where it showed
    the whole day."""
    begins, ends = by.day(date.fromisoformat(day["day"]))
    if day["seen"] == [[begins, ends]]:
        return ""
    return engines._and([
        f"{by.written(first, TIME)} to {'24:00' if last == ends else by.written(last, TIME)}"
        for first, last in day["seen"]])


def _hours(days: list[dict], by: clock.Clock) -> list[str]:
    """A sentence on the hours that were seen, one for each kind of day. What begins at another hour
    stood on no picture, and nobody can say that there is nothing."""
    kinds: dict[str, list[str]] = {}
    for day in days:
        if day["picture"]:
            kinds.setdefault(hours(day, by), []).append(calendar_weeks.weekday(day["day"]))
    rest = "What begins at another hour is not in this list."
    if len(kinds) == 1:
        [seen] = kinds
        return [f"The picture showed {seen} of each day. {rest}"] if seen else []
    return [f"The picture showed {seen} of {engines._and(names)}. {rest}"
            for seen, names in kinds.items() if seen]
