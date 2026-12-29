"""`jobos server work`: what the recorded time of a job went to, on a day, on several days or for
one piece of work.

Like the other managing commands it works on the server's records directly. It needs no server that
runs, and it changes nothing. `jobos.server.work` says what a day, several days or one piece of work
has, and its lengths are printed as they stand there.

A title or a sentence can come from an agent that took it from a screen, on which anything can
stand. So all of it is printed the way `tasks_cli` prints the words of a chat, and nothing in it
drives the terminal. The times are those of the job's clock (`jobos.server.clock`), as the last line
says.
"""

from __future__ import annotations

import argparse
import contextlib
import csv
import io
import sys
import time
from datetime import date, timedelta

from jobos import paths
from jobos.server import clock, run, tasks_cli, text_cli, text_engines, text_search, work, work_cut
from jobos.server.refused import Refused

WHY = {"still": ("Not counted: ", ", nothing changed on the screen"),
       "not_recorded": ("Not recorded: ", ""), "deleted": ("Deleted: ", "")}
"""What stands before the times that do not count and after them, by the reason that the cut
gives."""

SUMS = {"work": "Work", "no_work": "No work", "unnamed": "Without a name", "out": "In no piece"}
"""What the time of a day can be, by the word that the records have for it."""

BELOW = " " * 6
"""What stands before a line that belongs to the piece of work above it."""

TITLE = 32
"""A title of a piece of work has so much room at the least, so that the lengths stand in the same
column on most days."""

DAYS = 7
"""So many days have a column each. More are shown by weeks."""


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the commands to `jobos server`. `guarded` turns what the records refuse into one line on
    the terminal, as it does for the other commands."""
    show = actions.add_parser(
        "work", help="show what the recorded time of a job went to",
        description="Show what the recorded time of a job went to: its pieces of work, each with "
                    "its number, its times and a sentence for the day, and the stretches that have "
                    "no name yet. JobOS counts every length from the recordings. Time in which "
                    f"nothing changed on the screen for {work_cut.NUMBERS.still} minutes or more "
                    "is not counted.")
    show.add_argument("job")
    when = show.add_mutually_exclusive_group()
    when.add_argument("--day", help="a day such as 2026-03-14 (default: today)")
    when.add_argument("--week", nargs="?", const="", metavar="DAY",
                      help="the hours of the week of a day, from Monday on (default: this week)")
    when.add_argument("--from", dest="begin", metavar="DAY",
                      help=f"the hours of the days from this one on, {work.MOST_DAYS} at the most")
    when.add_argument("--piece", metavar="PIECE",
                      help="one piece of work with its days and where you stopped, by its number "
                           "or by words of its title")
    show.add_argument("--to", dest="end", metavar="DAY",
                      help="with --from: the last of the days (default: today)")
    form = show.add_mutually_exclusive_group()
    form.add_argument("--json", action="store_true")
    form.add_argument("--csv", action="store_true",
                      help="print a line for each piece of work and day, for a spreadsheet")
    show.set_defaults(run=guarded(_work), refuse=show.error)


@contextlib.contextmanager
def _records(job: str):
    """The server's records, for one command about a job that exists, and what a question about its
    work takes: the clock of the job, the settings of the server and the moment."""
    now = int(time.time())
    with tasks_cli._records(job) as store:
        yield store, clock.of(store, job), run.command_settings(paths.dirs()), now


def _no_piece(job: str, piece: int | str) -> ValueError:
    return ValueError(f"This job has no piece of work {piece}. Its pieces are listed with: "
                      f"jobos server work {job} --from DAY --to DAY")


def _work(args: argparse.Namespace) -> int:
    if args.end is not None and args.begin is None:
        args.refuse("--to goes with --from")
    if args.piece is not None:
        if args.csv:
            args.refuse("--csv goes with a day or with several, and not with --piece")
        return _piece(args)
    if args.csv or args.week is not None or args.begin is not None:
        return _hours(args)
    return _day(args)


# A day

def _day(args: argparse.Namespace) -> int:
    with _records(args.job) as (store, by, settings, now):
        answer = store.work.day(args.job, text_cli._cli()._asked_day(args.day, now, by), by,
                                settings, now)
        names, stands = text_cli._names(store, args.job), store.screen_text.state()
        skipped = text_engines.skipped(settings, store.clients())
    if args.json:
        return text_cli._print(answer)
    # What is older than this is not read any more, and neither is what a setting leaves out.
    reads = answer["reading"]["sentence"] is None
    oldest = now - 86400 * text_search.back_days(settings)
    _say_day(args.job, answer, by, names, waits=lambda one: (
        reads and one["to"] > oldest and skipped.isdisjoint(one["clients"])))
    if not reads and answer["unnamed"]:
        tasks_cli._say(text_engines.standing(settings, stands, by))
    tasks_cli._say_whose(by)
    return 0


def _say_day(job: str, answer: dict, by: clock.Clock, names: dict[str, str], waits) -> None:
    """Print a day. `names` are those of the computers, and `waits` says of a stretch whose words
    are not read whether they still will be."""
    day, sums = _named(answer["day"]), answer["sums"]
    if not any(sums.values()):
        if any(computer["deleted"] for computer in answer["reading"]["computers"]):
            tasks_cli._say(f"Nothing is left of {day}: what was recorded was deleted.")
        else:
            so_far = " so far" if answer["until"] < answer["to"] else ""
            tasks_cli._say(f"Nothing was recorded on {day}{so_far}.")
        return
    pieces = sorted(answer["pieces"], key=lambda one: -one["minutes"])
    counting = [one for one in pieces if one["counts"]]
    if counting or not sums["unnamed"]:
        within = f" in {text_cli._cli()._counted(len(counting), 'piece')}" if counting else ""
        tasks_cli._say(f"{day}, {job}: {work.length(sums['work'])} of work{within}.")
    else:
        tasks_cli._say(f"{day}, {job}: {work.length(sums['unnamed'])} without a name.")
    tasks_cli._say()
    lists = {name: _listed(answer[name], by, names, waits) for name in ("unnamed", "out")}
    if answer["small"]:
        minutes = sum(ends - begins for begins, ends, _ in answer["small"]) // 60
        places = text_cli._cli()._counted(len(answer["small"]), "place")
        lists["unnamed"].append(f"  {work.length(minutes)} in {places} of less than "
                                f"{work_cut.NUMBERS.short} minutes")
    if sums["unnamed"] == sum(sums.values()):       # which the first line has said
        for line in lists["unnamed"]:
            tasks_cli._say(line)
        tasks_cli._say()
        if not any(one["left"] for one in answer["unnamed"]):
            tasks_cli._say("Nobody has named this day yet.")
    else:
        _say_pieces(counting, by)
        if counting:
            tasks_cli._say()
        for name in ("no_work", "unnamed", "out"):
            if sums[name]:
                tasks_cli._say(f"{SUMS[name]}: {work.length(sums[name])}")
            if name == "no_work":
                _say_pieces([one for one in pieces if not one["counts"]], by)
            for line in lists.get(name, ()):
                tasks_cli._say(BELOW + line.strip())
    _say_rest(answer, by)


def _say_pieces(pieces: list[dict], by: clock.Clock) -> None:
    """Print the pieces of work of a day, each with its times and what was done."""
    titles = {one["id"]: tasks_cli._line(one["title"]) for one in pieces}
    wide = max([TITLE, *map(len, titles.values())])
    for one in pieces:
        since = f"goes on from {_named(one['before'])}" if one["before"] else "new"
        tasks_cli._say(f"{one['id']:4}  {titles[one['id']]:{wide}}  "
                       f"{work.length(one['minutes']):>10}   {since}")
        tasks_cli._say(BELOW + ", ".join(_time(stretch, by) for stretch in one["stretches"]))
        for sentence in one["sentences"]:
            tasks_cli._say(BELOW + tasks_cli._line(sentence["text"]))


def _listed(stretches: list[dict], by: clock.Clock, names: dict[str, str], waits) -> list[str]:
    """A line for each of these stretches that are in no piece of work. The computers are named
    where several speak for them."""
    several = len({client for one in stretches for client in one["clients"]}) > 1
    rows = [(_time(one, by), *([", ".join(names[client] for client in one["clients"])]
                               if several else []), _what(one, waits(one)))
            for one in stretches]
    return text_cli._cli()._columns(rows)


def _say_rest(answer: dict, by: clock.Clock) -> None:
    """Print what counts although nobody could check it, and what does not count."""
    unchecked = [one for one in answer["unnamed"] if one["meeting"] is None
                 and one["words"] in ("in_part", "unread", "failed")
                 and one["minutes"] >= work_cut.NUMBERS.still]
    if unchecked:
        tasks_cli._say("Counts whole, because not all of its words are read: "
                       + ", ".join(_span(one["from"], one["to"], by) for one in unchecked))
    stretches = [*answer["unnamed"], *answer["out"],
                 *(stretch for one in answer["pieces"] for stretch in one["stretches"])]
    aside = sorted([*(one[:3] for one in answer["aside"]),
                    *(gap for one in stretches for gap in one["gaps"])])
    for why, (before, after) in WHY.items():
        spans = [_span(begins, ends, by) for begins, ends, its in aside if its == why]
        if spans:
            tasks_cli._say(before + ", ".join(spans) + after)


def _what(stretch: dict, waits: bool) -> str:
    """What stands for a stretch that is in no piece of work, or why nothing does."""
    if stretch["meeting"] is not None:
        what = (f"a meeting: {tasks_cli._line(stretch['head'])}" if stretch["head"] else
                f"a meeting, {stretch['meeting']}")
    elif stretch["head"]:
        what = tasks_cli._line(stretch["head"])
    else:
        what = {"unread": "recorded, not read yet" if waits else "recorded, not read",
                "failed": "could not be read"}.get(stretch["words"], "no words on the screen")
    left = " (the daily pass did not say what this was)" if stretch.get("left") else ""
    return what + left


# Several days

def _hours(args: argparse.Namespace) -> int:
    with _records(args.job) as (store, by, settings, now):
        answer = store.work.hours(args.job, *_days(args, now, by), by, settings, now)
    if args.json:
        return text_cli._print(answer)
    if args.csv:
        return _say_table(answer)
    _say_hours(answer)
    tasks_cli._say_whose(by)
    return 0


def _days(args: argparse.Namespace, now: int, by: clock.Clock) -> tuple[date, date]:
    """The first and the last of the days that a command names, by the clock of the job."""
    asked = text_cli._cli()._asked_day
    if args.begin is not None:
        return asked(args.begin, now, by), asked(args.end, now, by)
    if args.week is None:
        return (asked(args.day, now, by),) * 2
    day = asked(args.week or None, now, by)
    monday = day - timedelta(days=day.weekday())
    return monday, min(monday + timedelta(days=6), by.date(now))


def _say_hours(answer: dict) -> None:
    """Print the hours of some days: a row for each piece of work, and one for each of the sums."""
    days = [date.fromisoformat(day) for day in answer["days"]]
    if not any(sum(answer[name]) for name in SUMS):
        tasks_cli._say(f"No recorded time from {_named(str(days[0]))} to {_named(str(days[-1]))}.")
        return
    if len(days) > DAYS:
        tasks_cli._say("By weeks from Monday on, each under its first day. `--csv` has the single "
                       "days.")
        starts = [number for number, day in enumerate(days) if not number or not day.weekday()]
        columns = {f"{days[first].day} {days[first]:%b}": range(first, end)
                   for first, end in zip(starts, [*starts[1:], len(days)])}
    else:
        columns = {f"{day:%a} {day.day}": [number] for number, day in enumerate(days)
                   if day.weekday() < 5 or any(answer[name][number] for name in SUMS)}

    def row(number: str, title: str, minutes: list[int]) -> list[str]:
        times = [*(sum(minutes[one] for one in column) for column in columns.values()),
                 sum(minutes)]
        return [number, title, *(f"{time // 60}:{time % 60:02}" if time else "-"
                                 for time in times)]

    rows = [["", "", *columns, "Sum"],
            *(row(str(one["id"]), tasks_cli._line(one["title"]), one["minutes"])
              for one in answer["pieces"] if one["counts"]),
            *(row("", said, answer[name]) for name, said in SUMS.items()
              if name == "work" or any(answer[name]))]
    wide = [max(2, *map(len, column)) for column in zip(*rows)]
    for number, title, *times in rows:
        tasks_cli._say("  " + "  ".join([
            f"{number:>{wide[0]}}", f"{title:{wide[1]}}",
            *(f"{time:>{width}}" for time, width in zip(times, wide[2:]))]))


def _say_table(answer: dict) -> int:
    """Print a line for each piece of work and day, and as an error what is in none of them."""
    out = io.StringIO()
    table = csv.writer(out, lineterminator="\n")
    table.writerow(("day", "piece", "title", "minutes", "hours"))
    for number, day in enumerate(answer["days"]):
        table.writerows((day, one["id"], _cell(one["title"]), one["minutes"][number],
                         f"{one['minutes'][number] / 60:.2f}")
                        for one in answer["pieces"] if one["counts"] and one["minutes"][number])
    tasks_cli._say(out.getvalue().rstrip("\n"))
    missing = [f"{work.length(sum(answer[name]))} {what}" for name, what in (
        ("no_work", "of no work"), ("unnamed", "without a name"), ("out", "in no piece"))
        if any(answer[name])]
    if missing:
        print(f"Not in this table: {', '.join(missing)}.", file=sys.stderr)
    return 0


def _cell(title: str) -> str:
    """A title in a table for a spreadsheet, which takes a text that begins with one of these signs
    for a formula. An agent can have taken this one from a screen."""
    title = tasks_cli._line(title)
    return f"'{title}" if title.startswith(("=", "+", "-", "@")) else title


# A piece of work

def _piece(args: argparse.Namespace) -> int:
    with _records(args.job) as (store, by, settings, now):
        try:
            answer = store.work.piece(args.job, args.piece, by, settings, now)
        except Refused as error:
            raise _no_piece(args.job, args.piece) if error.code == "no_piece" else error
        names = text_cli._names(store, args.job)
    if args.json:
        return text_cli._print(answer)
    if answer["piece"] is not None:
        _say_piece(args.job, answer["piece"], answer["stopped"], by, names)
    elif answer["others"]:
        tasks_cli._say("Several pieces of work fit. Ask for one by its number:")
        wide = max(len(tasks_cli._line(one["title"])) for one in answer["others"])
        for one in answer["others"]:
            tasks_cli._say(f"{one['id']:4}  {tasks_cli._line(one['title']):{wide}}  last on "
                           f"{_named(one['last'])}")
    else:
        tasks_cli._say("No piece of work has these words in its title or in a sentence.")
    tasks_cli._say_whose(by)
    return 0


def _say_piece(job: str, piece: dict, stopped: dict, by: clock.Clock,
               names: dict[str, str]) -> None:
    """Print a piece of work: where the person stopped, and then its days."""
    more = " or more" if len(piece["days"]) == work.MOST_DAYS else ""
    tasks_cli._say(f"{piece['id']}  {tasks_cli._line(piece['title'])}: "
                   f"{work.length(piece['minutes'])} on "
                   f"{text_cli._cli()._counted(len(piece['days']), 'day')}{more}"
                   f"{'' if piece['counts'] else ', no work'}.")
    if piece["joined"]:
        tasks_cli._say("Joined to it: " + ", ".join(
            f"{one['id']} {tasks_cli._line(one['title'])}" for one in piece["joined"]))
    tasks_cli._say()
    day = _named(str(by.date(stopped["at"])))
    tasks_cli._say(f"You stopped on {day} at {by.written(stopped['to'], '%H:%M')}, after "
                   f"{work.length(stopped['minutes'])}:")
    if stopped["sentence"]:
        tasks_cli._say(BELOW + tasks_cli._line(stopped["sentence"]))
    if stopped["head"]:
        tasks_cli._say(f"{BELOW}On the screen then: {tasks_cli._line(stopped['head'])}")
    if stopped["film"] == "kept":
        # With several computers the command has to be told whose picture is meant.
        name = names[stopped["client"]]
        named = name if text_cli._PLAIN.fullmatch(name) else stopped["client"]
        whose = f" --client {named}" if len(set(names.values())) > 1 else ""
        at = by.written(stopped["at"], "%Y-%m-%dT%H:%M").replace(" ", "")
        tasks_cli._say(f"{BELOW}The picture of that moment: jobos server frame {job}{whose} "
                       f"--at {at}")
    else:
        tasks_cli._say(f"{BELOW}The picture of that moment is no longer kept.")
    tasks_cli._say()
    for one in piece["days"]:
        times = ", ".join(_time(stretch, by) for stretch in one["stretches"])
        tasks_cli._say(f"  {_named(one['day']):20}   {work.length(one['minutes']):>10}   {times}")
        for sentence in one["sentences"]:
            tasks_cli._say(BELOW + tasks_cli._line(sentence["text"]))


# What is said of a day and of a time

def _named(day: str) -> str:
    return f"{date.fromisoformat(day):%A %Y-%m-%d}"


def _time(stretch: dict, by: clock.Clock) -> str:
    """From when to when a stretch goes, with its length where that is another one. The times of a
    meeting without words are not exact."""
    about = ("about " if stretch.get("meeting") is not None and stretch["words"] != "read" else "")
    span = _span(stretch["from"], stretch["to"], by)
    if not about and 60 * stretch["minutes"] == stretch["to"] - stretch["from"]:
        return span
    return f"{span} ({about}{work.length(stretch['minutes'])})"


def _span(begins: int, ends: int, by: clock.Clock) -> str:
    return f"{by.written(begins, '%H:%M')} to {by.written(ends, '%H:%M')}"
