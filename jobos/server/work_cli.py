"""`jobos server work`: the recorded time of a day, cut into stretches, each with the title that
stood on the screen for the longest time.

Like the other managing commands it works on the server's records directly. It needs no server that
runs, and it changes nothing. `jobos.server.work_cut` cuts the day and counts its minutes.

What stood on a screen can be anything. It is printed the way `tasks_cli` prints the words of a
chat, so that nothing in it drives the terminal. The times are those of the job's clock
(`jobos.server.clock`).
"""

from __future__ import annotations

import argparse
import time
from datetime import date

from jobos import paths
from jobos.server import (clock, digest, run, tasks_cli, text_cli, text_engines, text_search,
                          work_cut)
from jobos.server.store import Store

WHY = {"still": ("Not counted: ", ", nothing changed on the screen"),
       "not_recorded": ("Not recorded: ", ""), "deleted": ("Deleted: ", "")}
"""What stands before the times that do not count and after them, by the reason that the cut
gives."""


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the command to `jobos server`. `guarded` turns what the records refuse into one line on
    the terminal, as it does for the other commands."""
    work = actions.add_parser(
        "work", help="show the recorded time of a day in stretches",
        description="Show the recorded time of a day of a job in stretches, each with the title "
                    "that stood on the screen for the longest time. A stretch ends where nothing "
                    "was recorded for a while, where a meeting begins or ends, and where the words "
                    "on the screen become others. Time in which nothing changed on the screen for "
                    f"{work_cut.NUMBERS.still} minutes or more is not counted.")
    work.add_argument("job")
    work.add_argument("--day", help="a day such as 2026-03-14 (default: today)")
    work.add_argument("--json", action="store_true")
    work.set_defaults(run=guarded(_work))


def _work(args: argparse.Namespace) -> int:
    now = int(time.time())
    with tasks_cli._records(args.job) as store:
        by = clock.of(store, args.job)
        settings = run.command_settings(paths.dirs())
        answer = _day(store, args.job, text_cli._cli()._asked_day(args.day, now, by), by, settings,
                      now)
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


def _day(store: Store, job: str, day: date, by: clock.Clock, settings: dict, now: int) -> dict:
    """A day of a job in the form in which a request answers it: all of its time is `unnamed`."""
    first, last = by.day(day)
    asked = text_search.asked(store, job, settings, first, last, now)
    cut = work_cut.cut(asked)
    unnamed = []
    for stretch, told in zip(cut["stretches"], digest.stretches(asked, cut["stretches"], 0)):
        if stretch["meeting"] is not None:
            notes, _ = store.notes.listed(job, meeting=stretch["meeting"])
            told["head"] = notes[0]["title"] if notes else None
        unnamed.append({**stretch, "left": False, **told})
    minutes = sum(one["minutes"] for one in unnamed) + sum(
        ends - begins for begins, ends, _ in cut["small"]) // 60
    return {"day": str(day), "from": first, "to": last, "until": min(max(now, first), last),
            "sums": {"work": 0, "no_work": 0, "unnamed": minutes, "out": 0},
            "pieces": [], "unnamed": unnamed, "out": [], "small": cut["small"],
            "aside": [one for one in cut["aside"] if not any(
                stretch["from"] < one[0] < stretch["to"] for stretch in unnamed)],
            "known": [], "open": [], "naming": False,
            "reading": text_search.reading(store, job, settings, first, last)}


# What is printed of a day

def _say_day(job: str, answer: dict, by: clock.Clock, names: dict[str, str], waits) -> None:
    """Print a day. `names` are those of the computers, and `waits` says of a stretch whose words
    are not read whether they still will be."""
    day = f"{date.fromisoformat(answer['day']):%A %Y-%m-%d}"
    if not answer["sums"]["unnamed"]:
        if any(computer["deleted"] for computer in answer["reading"]["computers"]):
            tasks_cli._say(f"Nothing is left of {day}: what was recorded was deleted.")
        else:
            so_far = " so far" if answer["until"] < answer["to"] else ""
            tasks_cli._say(f"Nothing was recorded on {day}{so_far}.")
        return
    tasks_cli._say(f"{day}, {job}: {_length(answer['sums']['unnamed'])} without a name.")
    several = len({client for one in answer["unnamed"] for client in one["clients"]}) > 1
    rows = [(_time(one, by), *([", ".join(names[client] for client in one["clients"])]
                               if several else []), _what(one, waits(one)))
            for one in answer["unnamed"]]
    if rows:
        tasks_cli._say()
        for line in text_cli._cli()._columns(rows):
            tasks_cli._say(line)
    tasks_cli._say()
    tasks_cli._say("Nobody has named this day yet.")
    _say_rest(answer, by)


def _say_rest(answer: dict, by: clock.Clock) -> None:
    """Print what counts and is not listed, what counts although nobody could check it, and what
    does not count."""
    if answer["small"]:
        minutes = sum(ends - begins for begins, ends, _ in answer["small"]) // 60
        places = text_cli._cli()._counted(len(answer["small"]), "place")
        tasks_cli._say(f"{_length(minutes)} in {places} of less than {work_cut.NUMBERS.short} "
                       "minutes")
    unchecked = [one for one in answer["unnamed"] if one["meeting"] is None
                 and one["words"] in ("in_part", "unread", "failed")
                 and one["minutes"] >= work_cut.NUMBERS.still]
    if unchecked:
        tasks_cli._say("Counts whole, because not all of its words are read: "
                       + ", ".join(_span(one["from"], one["to"], by) for one in unchecked))
    aside = sorted([*(one[:3] for one in answer["aside"]),
                    *(gap for one in answer["unnamed"] for gap in one["gaps"])])
    for why, (before, after) in WHY.items():
        spans = [_span(begins, ends, by) for begins, ends, its in aside if its == why]
        if spans:
            tasks_cli._say(before + ", ".join(spans) + after)


def _time(stretch: dict, by: clock.Clock) -> str:
    """From when to when a stretch goes, with its length where that is another one. The times of a
    meeting without words are not exact."""
    about = "about " if stretch["meeting"] is not None and stretch["words"] != "read" else ""
    span = _span(stretch["from"], stretch["to"], by)
    if not about and 60 * stretch["minutes"] == stretch["to"] - stretch["from"]:
        return span
    return f"{span} ({about}{_length(stretch['minutes'])})"


def _what(stretch: dict, waits: bool) -> str:
    """What stands for a stretch without a name, or why nothing does."""
    if stretch["meeting"] is not None:
        return (f"a meeting: {tasks_cli._line(stretch['head'])}" if stretch["head"] else
                f"a meeting, {stretch['meeting']}")
    if stretch["head"]:
        return tasks_cli._line(stretch["head"])
    return {"unread": "recorded, not read yet" if waits else "recorded, not read",
            "failed": "could not be read"}.get(stretch["words"], "no words on the screen")


def _span(begins: int, ends: int, by: clock.Clock) -> str:
    return f"{by.written(begins, '%H:%M')} to {by.written(ends, '%H:%M')}"


def _length(minutes: int) -> str:
    """So many minutes as a person reads them: `45 min`, `1 h 07 min`, `2 h`."""
    hours, rest = divmod(minutes, 60)
    if not hours:
        return f"{rest} min"
    return f"{hours} h {rest:02} min" if rest else f"{hours} h"
