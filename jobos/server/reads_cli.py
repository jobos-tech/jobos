"""`jobos server reads`: what the agents of a job have read, from the server's records.

Like the other managing commands it works on the records directly and does not need the server to be
running. `jobos.server.reads` says what leaves a line, and the command asks the function that
answers `GET /v1/owner/jobs/<job>/reads`. A server writes a line within a second after the answer
that it is of.

With `--of` the command answers another question: not what was read on a day, but what was read of
one, on whichever day that was. The days and the times are those of the job's clock
(`jobos.server.clock`). A sentence of a line has a place for its time, and `_time` fills it: with
the hours alone where they are of the day on which it was read.

An agent gives its name itself. It is printed the way `tasks_cli` prints a name, so that nothing in
it drives the terminal.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import date, timedelta

from jobos import paths
from jobos.server import clock, reads_api, run, tasks_cli, usage_cli
from jobos.server.reads import KEEP_DAYS
from jobos.server.store import Store

DAYS = 7
"""How many days the command shows where nothing else is asked for."""

NO_FENCE = ("This is a record and no fence: an agent that can use a terminal can read the files of "
            "JobOS itself, and that leaves no line.")
"""What the list is not, as the page says it too."""

UNNAMED = ("After an update of JobOS, Hermes stands here by its own name from its next start on; "
           f"until then its readings are among those of {reads_api.UNNAMED}. A script of yours "
           "gives no name either.")
"""What stands under a list that has such a program in it, as on the page."""


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the command to `jobos server`. `guarded` turns what the records refuse into one line on
    the terminal, as it does for the other commands."""
    listed = actions.add_parser(
        "reads", help="list what the agents of a job have read",
        description="List what JobOS gave the agents of a job, the newest first: when, which "
                    "agent, and what it was, such as the words on the screen from 10:00 to 11:00. "
                    "A search is listed with its days and never with its words. A line is kept "
                    f"for a year. {NO_FENCE}")
    listed.add_argument("job")
    which = listed.add_mutually_exclusive_group()
    which.add_argument("--days", type=int, default=DAYS, metavar="N",
                       help=f"how many days up to today, from 1 to {KEEP_DAYS} (default: {DAYS})")
    which.add_argument("--day", metavar="DAY",
                       help="what was read on one day, such as 2026-03-14")
    which.add_argument("--of", metavar="DAY",
                       help="what was read of one day, whenever that was")
    which.add_argument("--clear", action="store_true", help="remove the lines of the job")
    listed.add_argument("--json", action="store_true")
    listed.set_defaults(run=guarded(_reads))


def out_of_reach(read: dict) -> str:
    """What a person is told, before a stretch is deleted, of what a deletion does not reach. `read`
    is what `Reads.of` has of the stretch, and says who was given something of it and how often. The
    lines about that stay, which is said as well.

    Without such a line the sentence says what holds anyway: the list can have been cleared, and an
    agent that can use a terminal need not be in it. A program that gives no name can be a script of
    the person's, so nothing is said there of where its reading went."""
    rest = "what a person has saved or copied and what a package keeps for itself is out of reach."
    stay = f"That, {rest} The lines about it stay in the list of what agents have read."
    times, searches = read.get("reads", 0), read.get("searches", 0)
    if not times and not searches:
        return f"What an agent or an AI provider has kept of an answer, {rest}"
    if not times:
        return (f"Days that hold this time were searched {_often(searches)}, and what an agent "
                f"finds goes to the provider of its model. {stay}")
    names = sorted(read["agents"], key=lambda name: (name == reads_api.UNNAMED, name))
    *others, last = map(tasks_cli._line, names)
    who = f"{', '.join(others)} and {last}" if others else last
    if names[0] in (reads_api.UNNAMED, reads_api.NAMELESS):     # words of ours and no name
        who = who[0].upper() + who[1:]
    several = len(names) > 1
    where = ("what an agent reads goes to the provider of its model"
             if reads_api.UNNAMED in names else
             "what they read went to the providers of their models" if several else
             "what it read went to the provider of its model")
    also = f", and days that hold it were searched {_often(searches)}" if searches else ""
    return (f"{who} {'have' if several else 'has'} read this time {_often(times)}{also}; {where}. "
            f"{stay}")


def _often(number: int) -> str:
    return "once" if number == 1 else f"{number:,} times"


def _reads(args: argparse.Namespace) -> int:
    if not 1 <= args.days <= KEEP_DAYS:
        raise ValueError(f"--days is a whole number from 1 to {KEEP_DAYS}")
    store = Store(run.store_path(paths.prepare(paths.dirs())))
    try:
        job = store.job(args.job)["slug"]       # refuses a job that is not there
        if args.clear:
            number = store.reads.clear(job, "command")
            print(json.dumps({"cleared": number}) if args.json else
                  f"Cleared the list of what the agents of {job} have read, lines in it: {number}.")
            return 0
        by = clock.of(store, job)
        today = by.date(time.time())
        days, of = _asked(args, by, today)
        edges = sorted({edge for day in days for edge in by.day(day)})
        answer = store.reads.asked(job, edges, None if of is None else by.day(of))
    finally:
        store.close()
    if args.json:
        print(json.dumps(answer, indent=2))
        return 0
    for line in _printed(job, answer, days, of, by):
        tasks_cli._say(line)
    tasks_cli._say_whose(by)
    return 0


def _asked(args: argparse.Namespace, by: clock.Clock,
           today: date) -> tuple[list[date], date | None]:
    """The days on which something was read that the words of the command ask for, in the order of
    time, and the day of which it was read where they ask for one. Raises `ValueError` for a text
    that is no day, and for a day that is still to come or that the clock passes over."""
    text = args.day or args.of
    if text is None:
        return [today - timedelta(days=back) for back in reversed(range(args.days))], None
    try:
        day = date.fromisoformat(text)
    except ValueError:
        raise ValueError(f"not a day: {text} (try {today - timedelta(days=1)})") from None
    if day > today:
        raise ValueError(f"{day} is still to come")
    first, last = by.day(day)
    if first == last:
        raise ValueError(f"{day} has no hour: the clock is put forward over that day")
    if args.day is not None:
        return [day], None
    return [today - timedelta(days=back) for back in reversed(range(KEEP_DAYS))], day


def _printed(job: str, answer: dict, days: list[date], of: date | None,
             by: clock.Clock) -> list[str]:
    """The lines of the answer: what is asked for and the sum of all of it, each day with its sum
    and its lines, and what the list is and how far it goes back."""
    what = (f"{of} from {job}" if of is not None else
            f"{job} from {days[0]} to {days[-1]}" if len(days) > 1 else f"{job} on {days[0]}")
    if answer["days"]:
        found = [f"What agents read of {what}"]
        if len(answer["days"]) > 1:
            found += _sums(answer)
    else:
        # The list can have begun later or been cleared, so it does not say that nothing was read.
        found = [f"The list has nothing that an agent read of {what}."]
    for one in answer["days"]:
        day = by.date(one["from"])
        # Of one day alone, its hours say enough.
        known = day if of is None else of
        found += ["", f"{'' if of is None else 'Read on '}{day}, "
                      f"{usage_cli._WEEKDAYS[day.weekday()]}", *_sums(one)]
        for line in one["lines"]:
            said = line["said"].replace("{}", _time(line, by, known))
            found.append(f"  {by.written(line['at'], '%H:%M:%S')}  "
                         f"{tasks_cli._line(line['agent'])}: {tasks_cli._line(said)}")
        if one["left_out"]:
            found.append(f"  and before them {one['left_out']:,} more, which are left out here")
    found += ["", NO_FENCE]
    if any(one["agent"] == reads_api.UNNAMED for one in answer["agents"]):
        found.append(UNNAMED)
    if answer["since"] is None:
        return [*found, "The list is empty: nothing was read since JobOS began to keep it, or it "
                        "was cleared."]
    begins = by.date(answer["since"])
    return [*found, f"The list begins on {begins}: what was read before that is not in it.",
            "A line goes from it after a year."]


def _sums(answer: dict) -> list[str]:
    """What each agent read in a day or in all of them, a line for each."""
    return [f"{tasks_cli._line(one['agent'])}: {tasks_cli._line(one['said'])}"
            for one in answer["agents"]]


def _time(line: dict, by: clock.Clock, day: date) -> str:
    """The time of a line as it stands in the line's sentence: in hours and minutes, with the day
    in front where that is not `day`, on which the line was left. Whole days are told as days, and
    so is the time of a search."""
    first, last, form = line["first"], line["last"], line["form"]
    if form is None:
        return ""

    def told(moment: float, known: date, hour: str | None = None) -> str:
        """A moment for who knows that it is of the day `known`, unless its day is said."""
        its = by.date(moment)
        return ("" if its == known else f"{its} ") + (hour or by.written(moment, "%H:%M"))

    if form in ("moment", "start"):
        return told(first, day)
    ends = by.date(last - 1)
    if first is None:
        return f"every day up to {ends}"
    begins = by.date(first)
    if form == "days" or (first, last) == (by.day(begins)[0], by.day(ends)[1]):
        return f"{begins}" if begins == ends else f"{begins} to {ends}"
    opens = told(first, day)
    # A stretch up to midnight ends with its own day. Several pictures can be of one minute.
    closes = told(last - 1, begins, "24:00") if last == by.day(ends)[1] else told(last, begins)
    return opens if opens.endswith(closes) else f"{opens} to {closes}"
