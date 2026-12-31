"""`jobos server work` and `jobos server piece`: what the recorded time of a job went to, and
putting that right.

Like the other managing commands they work on the server's records directly and need no server that
runs. `jobos.server.work` says what a day, several days or one piece of work has, and its lengths
are printed as they stand there. `jobos.server.work_names` makes every change and has the rules for
it. Whoever sits at the terminal is the person, so he may change everything.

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
import re
import sys
import time
from datetime import date, timedelta

from jobos import paths
from jobos.server import (clock, digest, present, run, tasks_cli, text_cli, text_engines,
                          text_search, which_job, work, work_cut, work_names)
from jobos.server.refused import Refused
from jobos.server.store import Store

WHY = {"untouched": ("Not counted: ", ", nobody touched the computer"),
       "still": ("Not counted: ", ", nothing changed on the screen"),
       "not_recorded": ("Not recorded: ", ""), "deleted": ("Deleted: ", "")}
"""What stands before the times that do not count and after them, by the reason that the cut
gives."""

QUIET = {"untouched": "Nobody had touched the computer",
         "still": "Nothing had changed on the screen"}
"""What was so in time that was recorded and does not count. A person can say that it does."""

SUMS = {"work": "Work", "no_work": "No work", "unnamed": "Without a name", "out": "In no piece"}
"""What the time of a day can be, by the word that the records have for it."""

BELOW = " " * 6
"""What stands before a line that belongs to the piece of work above it."""

TITLE = 32
"""A title of a piece of work has so much room at the least, so that the lengths stand in the same
column on most days."""

DAYS = 7
"""So many days have a column each. More are shown by weeks."""

NAMED = 3
"""So many of the pieces that lost time by a change are named. Of the others it is said how many
there are."""


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the commands to `jobos server`. `guarded` turns what the records refuse into one line on
    the terminal, as it does for the other commands."""
    show = actions.add_parser(
        "work", help="show what the recorded time of a job went to",
        description="Show what the recorded time of a job went to: its pieces of work, each with "
                    "its number, its times and a sentence for the day, and the stretches that have "
                    "no name yet. JobOS counts every length from the recordings. Time in which "
                    "nobody touched the computer or nothing changed on the screen for "
                    f"{work_cut.NUMBERS.still} minutes or more is not counted.")
    which_job.may_be_left_out(show)
    when = show.add_mutually_exclusive_group()
    when.add_argument("--day", help="a day such as 2026-03-14 or yesterday (default: today)")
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
    _add_changes(actions, guarded)


def _add_changes(actions: argparse._SubParsersAction, guarded) -> None:
    change = actions.add_parser(
        "piece", help="correct what the recorded time of a job went to",
        description="Correct the pieces of work of a job. Each is named by the number that "
                    "`jobos server work` shows. What you have changed no agent changes again.")
    does = change.add_subparsers(dest="piece_action", metavar="ACTION", required=True)

    one = does.add_parser(
        "set", help="give a piece of work another title or sentence, or say whether it is work",
        description="Give a piece of work another title, give it another sentence for a day, or "
                    "say whether it is work. A piece that is no work is listed by itself and in no "
                    "sum of work.")
    _name_a_piece(one)
    what = one.add_mutually_exclusive_group(required=True)
    what.add_argument("--title", help="two to eight words for what is worked on")
    what.add_argument("--sentence", metavar="TEXT",
                      help="what was done on a day; an empty one takes the sentence away")
    what.add_argument("--work", dest="counts", action="store_true", default=None)
    what.add_argument("--no-work", dest="counts", action="store_false", default=None)
    one.add_argument("--day", help="with --sentence: the day of which it tells (default: today)")
    one.set_defaults(run=guarded(_set), refuse=one.error)

    join = does.add_parser(
        "join", help="have a piece of work count to another one",
        description="Have a piece of work count to another one, on every day. `part` takes the two "
                    "apart again.")
    _name_a_piece(join)
    join.add_argument("into", type=int, metavar="OTHER", help="the piece to which it counts then")
    join.set_defaults(run=guarded(_join))

    part = does.add_parser("part", help="have a joined piece of work count by itself again")
    _name_a_piece(part)
    part.set_defaults(run=guarded(_part))

    put = does.add_parser(
        "put", help="put recorded time into a piece of work, or out of every one",
        description="Put recorded time of a day into a piece of work, into a new one, or out of "
                    "every one. The two times of a stretch that `jobos server work` lists mean "
                    "what counts of it. Any other two mean all of the time between them, and then "
                    "time in which nothing changed on the screen counts too. Time that was not "
                    "recorded cannot be put anywhere.")
    put.add_argument("job")
    put.add_argument("first", metavar="FROM",
                     help="a time of the day such as 13:45, or a moment as `jobos server frame "
                          "--at` takes it")
    put.add_argument("until", metavar="TO", help="the same, where the time ends")
    put.add_argument("--day", help="the day of the two times (default: today)")
    where = put.add_mutually_exclusive_group(required=True)
    where.add_argument("--piece", type=int, metavar="PIECE", help="into this piece")
    where.add_argument("--title", help="into a new piece with this title")
    where.add_argument("--out", action="store_true",
                       help="out of every piece, so that it is in no sum")
    where.add_argument("--again", action="store_true", help="back to what has no name")
    put.set_defaults(run=guarded(_put))


def _name_a_piece(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("job")
    parser.add_argument("piece", type=int, metavar="PIECE",
                        help="its number, as `jobos server work` shows it")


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
        later = present.windows_later(store, paths.dirs(), args.job, answer["unnamed"])
    if args.json:
        return text_cli._print({**answer, "windows": later} if later else answer)
    # What is older than this is not read any more, and neither is what a setting leaves out.
    reads = answer["reading"]["sentence"] is None
    oldest = now - 86400 * text_search.back_days(settings)
    _say_day(args.job, answer, by, names, waits=lambda one: (
        reads and one["to"] > oldest and skipped.isdisjoint(one["clients"])))
    if later:
        tasks_cli._say(later)
    if not reads and any(one["meeting"] is None and one["words"] in ("unread", "in_part")
                         for one in answer["unnamed"]):
        tasks_cli._say(text_engines.standing(settings, stands, by))
    tasks_cli._say_whose(by)
    return 0


def _say_day(job: str, answer: dict, by: clock.Clock, names: dict[str, str], waits) -> None:
    """Print a day. `names` are those of the computers, and `waits` says of a stretch whose words
    are not read whether they still will be."""
    day, sums = _named(answer["day"]), answer["sums"]
    if not any(sums.values()):
        computers = answer["reading"]["computers"]
        coming = any(computer.get("coming") for computer in computers)
        if any(computer["deleted"] for computer in computers):
            said = f"Nothing is left of {day}: what was recorded was deleted."
        elif coming:
            said = f"Nothing of {day} is here yet."
        else:
            so_far = " so far" if answer["until"] < answer["to"] else ""
            said = f"Nothing was recorded on {day}{so_far}."
        tasks_cli._say(f"{said} {digest.COMING}" if coming else said)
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
                 and not one.get("checked") and one["minutes"] >= work_cut.NUMBERS.still]
    if unchecked:
        tasks_cli._say("Counts whole, because not all of its words are read: "
                       + ", ".join(_span(one["from"], one["to"], by) for one in unchecked))
    aside = _aside(answer)
    for why, (before, after) in WHY.items():
        spans = [_span(begins, ends, by) for begins, ends, its in aside if its == why]
        if spans:
            tasks_cli._say(before + ", ".join(spans) + after)


def _stretches(answer: dict) -> list[dict]:
    """Every stretch that the list of a day has, with a name or without."""
    return [*answer["unnamed"], *answer["out"],
            *(stretch for one in answer["pieces"] for stretch in one["stretches"])]


def _aside(answer: dict) -> list[list]:
    """What of a day does not count, each as `[from, to, why]`, between its stretches and in
    them. Where nobody touched the computer, why is `untouched`."""
    return sorted([begins, ends, "untouched" if [begins, ends] in holder.get("untouched", ())
                   else why]
                  for holder, name in ((answer, "aside"), *((one, "gaps")
                                                            for one in _stretches(answer)))
                  for begins, ends, why, *_ in holder[name])


def _what(stretch: dict, waits: bool) -> str:
    """What stands for a stretch that is in no piece of work, or why nothing does."""
    if stretch["meeting"] is not None:
        what = (f"a meeting: {tasks_cli._line(stretch['head'])}" if stretch["head"] else
                f"a meeting, {stretch['meeting']}")
    elif stretch["head"]:
        what = tasks_cli._line(stretch["head"])
    elif stretch.get("left_out"):
        what = digest.LEFT_OUT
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
        span = f"from {_named(str(days[0]))} to {_named(str(days[-1]))}"
        tasks_cli._say(f"Nothing {span} is here yet. {digest.COMING}" if answer.get("coming")
                       else f"No recorded time {span}.")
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


# What the person changes

def _set(args: argparse.Namespace) -> int:
    if args.day is not None and args.sentence is None:
        args.refuse("--day goes with --sentence")
    with _records(args.job) as (store, by, _, now):
        was, more = _one(store, args.job, args.piece), {}
        if args.sentence is not None:
            more = {"day": text_cli._cli()._asked_day(args.day, now, by), "sentence": args.sentence}
        if args.counts is not None and was["part_of"] is not None:
            raise ValueError(f"{_called(was)} counts to {was['part_of']}, so say it of that one")
        with _or_join(f"join {args.job} {args.piece}"):
            work_names.set_piece(store, args.job, "person", args.piece, by, now, "command",
                                 title=args.title, counts=args.counts, **more)
        one = _one(store, args.job, args.piece)
        spent = work.length(_minutes(store, args.job, args.piece))
    if args.title is not None:
        title, before = tasks_cli._line(one["title"]), tasks_cli._line(was["title"])
        tasks_cli._say(f'Piece {args.piece} is called "{title}" now.'
                       + (f' It was "{before}".' if before != title else ""))
    elif args.counts is not None:
        tasks_cli._say(f'"{tasks_cli._line(one["title"])}" is {"" if args.counts else "no "}work: '
                       f'its {spent} are in {"the sums" if args.counts else "no sum"} of work.')
    else:
        what = "Changed" if args.sentence.strip() else "Took away"
        tasks_cli._say(f"{what} the sentence of {_called(one)} for {_named(str(more['day']))}.")
    return 0


def _join(args: argparse.Namespace) -> int:
    with _records(args.job) as (store, by, _, now):
        _one(store, args.job, args.into)
        piece = _one(store, args.job, args.piece)
        work_names.join(store, args.job, "person", args.piece, args.into, now, "command")
        to, on_the_day = _on_its_last_day(store, args.job, args.piece, by)
    tasks_cli._say(f"{_called(piece)} counts to {_called(to)} now, on every day: {on_the_day}.")
    tasks_cli._say(f"`jobos server piece part {args.job} {args.piece}` takes it apart again.")
    return 0


def _part(args: argparse.Namespace) -> int:
    with _records(args.job) as (store, by, _, now):
        piece = _one(store, args.job, args.piece)
        if piece["part_of"] is None:
            tasks_cli._say(f"{_called(piece)} is joined to no other one.")
            return 0
        work_names.join(store, args.job, "person", args.piece, None, now, "command")
        _, on_the_day = _on_its_last_day(store, args.job, args.piece, by)
    tasks_cli._say(f"{_called(piece)} counts by itself again: {on_the_day}.")
    return 0


def _put(args: argparse.Namespace) -> int:
    with _records(args.job) as (store, by, settings, now):
        if args.piece is not None:
            _one(store, args.job, args.piece)
        day = text_cli._cli()._asked_day(args.day, now, by)
        first, until = _moment(args.first, day, by), _moment(args.until, day, by, ends=True)
        day = by.date(first)
        shown = store.work.day(args.job, day, by, settings, now)
        times, quiet = _meant(shown, first, until)
        whose = "" if args.day is None else f" --day {args.day}"
        with _or_join(f"put {args.job} {args.first} {args.until}{whose} --piece"):
            piece, took = work_names.put(store, args.job, "person", times, by, settings, now,
                                         "command", piece=args.piece, title=args.title,
                                         out=args.out, again=args.again)
        minutes = sum(ends - begins for begins, ends in times) // 60
        spent = f"{work.length(minutes)} of {_named(str(day))}"
        if piece is not None:
            called = _called(_one(store, args.job, piece))
            has = work.length(_minutes(store, args.job, piece, *by.day(day)))
    # Whoever types the two times of a stretch means the piece that has it, and need not be told
    # that it loses them. Of a piece that is gone by it he is told all the same: his list can be an
    # older one, in which the stretch had no name yet.
    his = [one["id"] for one in shown["pieces"] for stretch in one["stretches"]
           if (stretch["from"], stretch["to"]) == (first, until)]
    lost = _lost([one for one in took if one["ended"] or one["counts_to"] not in his])
    if args.again:
        tasks_cli._say(f"{spent} have no name again.{lost}")
    elif args.out:
        tasks_cli._say(f"Took {spent} out of every piece of work.{lost}")
    else:
        tasks_cli._say((f"Put {spent} into a new piece of work, {called}." if args.title is not None
                        else f"Put {spent} into {called}, which has {has} there now.") + lost)
        for why, what in QUIET.items():
            spans = " and ".join(f"from {_span(*span, by)}" for *span, its in quiet if its == why)
            if spans:
                tasks_cli._say(f"{what} {spans}; it counts because you say so.")
    return 0


def _lost(took: list[dict]) -> str:
    """What other pieces lost by a change, to stand behind what was done: a sentence for each of the
    first `NAMED`, and how many more there are."""
    rest = len(took) - NAMED
    said = [f'It took {work.length(one["minutes"])} out of "{tasks_cli._line(one["title"])}"'
            + ", of which nothing is left" * one["ended"] for one in took[:NAMED]]
    if rest > 0:
        said[-1] += f", and {rest} more piece{'s' * (rest > 1)} lost time"
    return "".join(f" {one}." for one in said)


def _one(store: Store, job: str, piece: int) -> dict:
    """The row of a piece of work, for a command that names it."""
    try:
        with store.transaction() as db:
            return store.work.one(db, job, piece)
    except Refused:
        raise _no_piece(job, piece) from None


def _called(piece: dict) -> str:
    return f'{piece["id"]} "{tasks_cli._line(piece["title"])}"'


@contextlib.contextmanager
def _or_join(command: str):
    """Where a title is refused because another piece has it, add the command that uses that piece.
    `command` lacks the number."""
    try:
        yield
    except Refused as error:
        if error.code != "title_known":
            raise
        raise ValueError(f"{str(error).removesuffix('.')}: jobos server piece {command} "
                         f"{error.more['piece']}") from None


def _rows(store: Store, job: str, first: int = 0, last: int = work.LATEST) -> list[dict]:
    with store.transaction() as db:
        return store.work.rows(db, job, first, last)


def _minutes(store: Store, job: str, piece: int, first: int = 0, last: int = work.LATEST) -> int:
    """How much time from `first` up to `last` counts to a piece, or is its own where it is joined
    to another."""
    return sum(min(row["until"], last) - max(row["start"], first)
               for row in _rows(store, job, first, last)
               if piece in (row["work"], row["counts_to"])) // 60


def _on_its_last_day(store: Store, job: str, piece: int, by: clock.Clock) -> tuple[dict, str]:
    """The piece to which the time of a piece counts, and how much counts to that one on the last
    day with time of this one."""
    [*_, last] = (row for row in _rows(store, job) if row["work"] == piece)
    day = by.date(last["until"] - 1)
    minutes = _minutes(store, job, last["counts_to"], *by.day(day))
    return _one(store, job, last["counts_to"]), f"{work.length(minutes)} on {day}"


def _moment(text: str, day: date, by: clock.Clock, ends: bool = False) -> int:
    """The moment that a person typed: a time of the day as the list prints it, with its offset
    where it comes twice, or what `jobos server frame --at` takes. A day `ends` at 24:00, which a
    clock shows as 00:00."""
    typed = re.fullmatch(r"(\d{1,2}:\d\d) ?([+-]\d\d:\d\d)?", text)
    if typed is None:
        return by.moment(text)
    if ends and text in ("24:00", "00:00", "0:00"):
        return by.day(day)[1]
    return by.moment(f"{day}T{typed[1]:0>5}{typed[2] or ''}")


def _meant(answer: dict, first: int, until: int) -> tuple[list, list]:
    """The parts of a day that a person means by two times, and what of them counts only because he
    named it, each as `[from, to, why]` with a word of `QUIET`.

    Where the two are those of a stretch in the list of the day, he means what counts of it, and its
    gaps stay out. Any other two mean all of the time between them, also that in which nothing
    changed on the screen or nobody touched the computer."""
    for one in _stretches(answer):
        if (one["from"], one["to"]) == (first, until):
            edges = [first, *(edge for *gap, _ in one["gaps"] for edge in gap), until]
            return [part for part in zip(edges[::2], edges[1::2]) if part[0] < part[1]], []
    return [(first, until)], [[max(begins, first), min(ends, until), why]
                              for begins, ends, why in _aside(answer)
                              if why in QUIET and begins < until and ends > first]


# What is said of a day and of a time

def _named(day: str) -> str:
    return f"{date.fromisoformat(day):%A %Y-%m-%d}"


def _time(stretch: dict, by: clock.Clock) -> str:
    """From when to when a stretch goes, with its length where that is another one. Those of a
    meeting are not exact where nobody knows when it began or ended."""
    about = "about " if stretch.get("about") else ""
    span = _span(stretch["from"], stretch["to"], by)
    if not about and 60 * stretch["minutes"] == stretch["to"] - stretch["from"]:
        return span
    return f"{span} ({about}{work.length(stretch['minutes'])})"


def _span(begins: int, ends: int, by: clock.Clock) -> str:
    return f"{by.written(begins, '%H:%M')} to {by.written(ends, '%H:%M')}"
