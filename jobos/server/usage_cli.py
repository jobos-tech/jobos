"""`jobos server usage`: what the models of a job's agent took, read from the server's records.

Like the other managing commands it works on the records directly and does not need the server to
be running. It first takes in the lines that wait in the directory `usage` beside the server's
state file, look by look until none waits, so that it counts every request that had ended when it
was asked. `jobos.server.usage` says what a line is and how the sums are made, and the command asks
the function that answers `GET /v1/owner/jobs/<job>/usage`.

The days and the hours are those of the job's clock (`jobos.server.clock`): a day can have 23 or 25
hours there, and an hour that comes twice is named with its offset. The last line says whose clock
it is, as the other commands say it. A name that a row holds is printed the way `tasks_cli` prints
one: a later JobOS can have written it, and nothing in it drives the terminal.
"""

from __future__ import annotations

import argparse
import json
import time
from datetime import date, timedelta

from jobos import paths
from jobos.server import agent_state, clock, run, tasks_cli, which_job
from jobos.server.store import Store

DAYS = 7
"""How many days the command shows where `--days` is left out."""

MOST = 366
"""How many days it shows at the most: a year, also one with a 29th of February."""

_WEEKDAYS = ("Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun")

WORKED = 10
"""How many of the tasks that the agent worked are named with what they took, the largest ones."""

_COLUMNS = {"requests": "requests", "new": "new input", "cached": "cached input",
            "output": "output"}
"""The columns of the sums: the key of each in the answer, and its head."""


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the command to `jobos server`. `guarded` turns what the records refuse into one line on
    the terminal, as it does for the other commands."""
    used = actions.add_parser(
        "usage", help="show what the models of a job's agent took",
        description="Show how many requests the agent of a job made to a model in Hermes and how "
                    "many tokens they took: by what they were for, by model and by day. New input "
                    "is what the provider did not read from its cache, and cached input is what "
                    "it read from there. The days are those of the job's clock.")
    which_job.may_be_left_out(used)
    stretch = used.add_mutually_exclusive_group()
    stretch.add_argument("--days", type=int, default=DAYS, metavar="N",
                         help=f"how many days up to today, from 1 to {MOST} (default: {DAYS})")
    stretch.add_argument("--day", metavar="DAY",
                         help="one day by its hours in place of the days, such as 2026-03-14")
    used.add_argument("--json", action="store_true")
    used.set_defaults(run=guarded(_usage))


def _usage(args: argparse.Namespace) -> int:
    if not 1 <= args.days <= MOST:
        raise ValueError(f"--days is a whole number from 1 to {MOST}")
    dirs = paths.prepare(paths.dirs())
    store = Store(run.store_path(dirs))
    try:
        job = store.job(args.job)["slug"]       # refuses a job that is not there
        by = clock.of(store, job)
        period, bars = _stretch(by, args, time.time())
        # A look takes in a bounded number of lines, and here none is to wait.
        while store.usage.take(dirs.state):
            pass
        agent = agent_state.told(dirs, job)
        answer = store.usage.asked(job, [*(first for _, first, _ in bars), bars[-1][2]],
                                   dirs.state, None if args.json else agent.get("models"))
    finally:
        store.close()
    if args.json:
        print(json.dumps(answer, indent=2))
        return 0
    if answer["since"] is None:
        from jobos import hermes        # which imports the server's modules

        nothing = (f"Nothing has been counted for {job} yet. JobOS counts what the job's agent "
                   "asks of a model in Hermes, from the next start of Hermes after: "
                   + hermes.in_a_row(hermes.gives(dirs, job)))
        if agent["has"] == agent_state.HERMES:
            nothing = (f"Nothing was asked of a model through the agent of {job} yet. JobOS counts "
                       "what it asks, from the next start of Hermes after it was given the job.")
        # What is told of all jobs can be why there is nothing of this one.
        lines = [nothing, *_of_all_jobs(answer, by)]
    else:
        each = "hour" if args.day is not None else "day"
        lines = [f"AI usage of {job}, {period}.", "", *_table(answer), "",
                 f"By {each}, new input and output together", *_amounts(bars, answer["bars"]),
                 "", *_sentences(answer, by)]
    for line in lines:
        tasks_cli._say(line)
    if len(lines) > 1:      # the sentence that nothing was counted names no day
        tasks_cli._say_whose(by)
    return 0


def _stretch(by: clock.Clock, args: argparse.Namespace,
             now: float) -> tuple[str, list[tuple[str, int, int]]]:
    """What the words of the command ask for: how the period is called, and its bars in the order
    of time, each with its name, its first second and the first second after it. Each bar begins
    where the one before it ends. The days are those of the clock `by` up to the day of the moment
    `now`, and the hours of a day are the ones that the clock gives (`Clock.hours`).

    Raises `ValueError` for a text that is no day, for a day that is still to come, and for one
    that the clock passes over.
    """
    today = by.date(now)
    if args.day is None:
        days = [today - timedelta(days=back) for back in reversed(range(args.days))]
        found = [(day, *by.day(day)) for day in days]
        # A day that the clock passes over has no moment, and no line.
        return (f"{days[0]} to {today}" if len(days) > 1 else str(today),
                [(f"{day}  {_WEEKDAYS[day.weekday()]}", first, last)
                 for day, first, last in found if first < last])
    day = clock.typed_day(args.day, today)
    if day > today:
        raise ValueError(f"{day} is still to come")
    hours = by.hours(day)
    if not hours:
        raise ValueError(f"{day} has no hour: the clock is put forward over that day")
    ends = [*(hour.start for hour in hours[1:]), by.day(day)[1]]
    return str(day), [(hour.name, hour.start, end) for hour, end in zip(hours, ends)]


def _table(answer: dict) -> list[str]:
    """The sums by what the requests were for and of all of them, and under these the sums by
    model, in columns that both share. A + stands behind a sum that is too low, because a request
    came back without that count."""
    words = [(tasks_cli._line(entry["name"]), entry) for entry in answer["what"]]
    models = [(_model(model), model) for model in answer["all"]["models"]]
    rows = [(label, [(f"{sums[key]:,}", "+" if sums["missing"].get(key) else " ")
                     for key in _COLUMNS])
            for label, sums in (*words, ("All", answer["all"]), *models)]
    wide = max(len(label) for label, _ in rows)
    widths = [max(len(head), *(len(cells[column][0]) for _, cells in rows))
              for column, head in enumerate(_COLUMNS.values())]

    def printed(label: str, cells: list[tuple[str, str]]) -> str:
        return (f"{label:{wide}} " + "".join(
            f"  {number:>{width}}{mark}" for (number, mark), width in zip(cells, widths))).rstrip()

    lines = [printed("", [(head, " ") for head in _COLUMNS.values()]),
             *(printed(*row) for row in rows[:len(words) + 1])]
    if models:
        lines += ["", "By model", *(printed(*row) for row in rows[len(words) + 1:])]
    return lines


def _model(model: dict) -> str:
    """How a model is called in its line: by its provider and its name, as far as Hermes gave
    them."""
    return tasks_cli._line(f"{model['provider']} {model['model']}") or "not named"


def _amounts(bars: list[tuple[str, int, int]], answered: list[dict]) -> list[str]:
    """A line for each bar: its name, and the new input and the output of its requests together.
    A + stands behind an amount that is too low."""
    found = []
    for (name, _, _), bar in zip(bars, answered):
        parts = bar["what"].values()
        low = any(part["missing"]["new"] or part["missing"]["output"] for part in parts)
        found.append((name, f"{sum(part['new'] + part['output'] for part in parts):,}",
                      "+" if low else ""))
    wide = max(len(name) for name, _, _ in found)
    most = max(len(amount) for _, amount, _ in found)
    return [f"{name:{wide}}    {amount:>{most}}{mark}" for name, amount, mark in found]


def _within(name: str) -> str:
    """The name of what requests were for as it stands within a sentence."""
    return tasks_cli._line(name[:1].lower() + name[1:])


def _beside(task: str, requests: int, failed: int) -> str:
    """The side requests of one name, and how many of them got no answer, where some did."""
    return (f"{tasks_cli._line(task)} {requests:,}"
            + (f" ({failed:,} got no answer)" if failed else ""))


def _worked(found: list[dict]) -> str:
    """What the tasks took that the agent worked, by their numbers."""
    each = ", ".join(f"task {one['task']} {one['new'] + one['output']:,}"
                     f"{'+' if one['missing']['new'] or one['missing']['output'] else ''}"
                     for one in found[:WORKED])
    more = f", and {len(found) - WORKED:,} more" if len(found) > WORKED else ""
    return f"What the autopilot took of new input and output: {each}{more}."


def _sentences(answer: dict, by: clock.Clock) -> list[str]:
    """What stands under the sums: a sentence for the side requests of each word that had some,
    for the other requests that got no answer and for those that came back without all of their
    counts, each only where there were such, then what is told of all jobs, and since when the job
    is counted. The days and the times are by `by`."""
    names = {entry["what"]: _within(entry["name"]) for entry in answer["what"]}
    said = []
    for entry in answer["what"]:
        count = sum(beside["requests"] for beside in entry["tasks"].values())
        if count:
            each = ", ".join(_beside(task, **beside) for task, beside in entry["tasks"].items())
            were = "was a side request" if count == 1 else "were side requests"
            said.append(f"{count:,} of the requests of {names[entry['what']]} {were} of Hermes: "
                        f"{each}.")
        if entry.get("worked"):
            said.append(_worked(entry["worked"]))
    total = answer["all"]
    last = total["failure"]
    if last:
        number = last["number"]
        where = (f"in {names[last['what']]} on {by.written(last['at'], '%Y-%m-%d at %H:%M')}: "
                 f"{last['said']}." + (f" {last['then']}" if "then" in last else ""))
        # `failed` counts the side requests as well, whose number stands in a sentence above.
        lost = (f"Of the other requests, {number:,}" if total["failed"] > number else
                "1 request" if number == 1 else f"{number:,} requests")
        said.append(f"{lost} got no answer. {'It' if number == 1 else 'The last'} was {where}")
    if total["incomplete"]:
        gave = ("1 request came back without all of its counts. What it gave"
                if total["incomplete"] == 1 else
                f"{total['incomplete']:,} requests came back without all of their counts. What "
                "they gave")
        said.append(f"{gave} is in the sums, and a + marks each sum that is too low by the rest.")
    said += _of_all_jobs(answer, by)
    said.append(f"Counted since {by.date(answer['since'])}. JobOS counts what this job's agent "
                "asks of a model in Hermes. An agent that reaches JobOS through `jobos mcp` asks "
                "its model by itself, and is not in here.")
    return said


def _of_all_jobs(answer: dict, by: clock.Clock) -> list[str]:
    """The sentences that are of all jobs together: for the requests that could be told to no job
    and for those that were not counted, each only where there were such. The days are by `by`."""
    said = []
    untold = answer["unattributed"]
    if untold["number"]:
        on = by.date(untold["last"])
        said.append("1 request of this computer's Hermes could not be told to a job, and is in "
                    f"no job's sums. It was on {on}." if untold["number"] == 1 else
                    f"{untold['number']:,} requests of this computer's Hermes could not be told "
                    f"to a job, and are in no job's sums. The last was on {on}.")
    dropped = answer["dropped"]
    if dropped["number"]:
        on = by.date(dropped["last"])
        why = "the server was stopped and too many waited, or the disk took no more."
        said.append(f"At least 1 request was not counted, on {on}: {why}"
                    if dropped["number"] == 1 else
                    f"At least {dropped['number']:,} requests were not counted, the last on {on}: "
                    f"{why}")
    return said
