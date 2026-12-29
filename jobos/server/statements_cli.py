"""`jobos server statement`: what was decided, promised and left open in a job, read from the
server's records.

Like the other managing commands they work on the records directly and do not need the server to be
running. `jobos.server.statements` keeps the statements and has every rule. What is said of one in
words is said as the text for a chat says it (`jobos.server.statements_api`), and the days and the
times are those of the job's clock (`jobos.server.clock`), as the last line says.

An agent writes most of the statements, and quotes what somebody said or wrote. So all of it is
printed the way `tasks_cli` prints what others wrote, and nothing in it drives the terminal.
"""

from __future__ import annotations

import argparse
import contextlib
import json
from itertools import pairwise
from typing import Iterable

from jobos import paths
from jobos.server import clock, run, tasks_cli
from jobos.server.statements import KINDS
from jobos.server.statements_api import BY, FOR_CHAT, SINCE, for_chat, heard, holds, named
from jobos.server.store import Store


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the commands to `jobos server`. `guarded` turns what the records refuse into one line on
    the terminal, as it does for the other commands."""
    statement = actions.add_parser(
        "statement", help="list, find and print what was decided, promised and left open in a job")
    does = statement.add_subparsers(dest="statement_action", metavar="ACTION", required=True)

    listing = does.add_parser(
        "list", help="list the statements, the newest first",
        description="List the statements of a job: those that you have written, accepted or "
                    "corrected, and then the unread ones, which an agent wrote and nobody has "
                    "checked, each the newest first.")
    listing.add_argument("job")
    listing.add_argument("--kind", choices=KINDS)
    listing.add_argument("--whose", metavar="NAME",
                         help="only those of this name, whatever its case; me is you")
    listing.add_argument("--unread", action="store_true",
                         help="only those that nobody has checked")
    listing.add_argument("--meeting", metavar="ID", help="only those from this meeting")
    listing.add_argument("--days", type=int, metavar="N",
                         help="only those that were recorded or changed in the last N days")
    listing.add_argument("--withdrawn", action="store_true",
                         help="also those that were withdrawn")
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(run=guarded(_list))

    search = does.add_parser("search", help="list the statements and the facts that hold every "
                                            "word")
    search.add_argument("job")
    search.add_argument("words", nargs="+", metavar="WORD",
                        help="found in a text, in a quote or in a name, whatever its case")
    search.add_argument("--kind", choices=KINDS)
    search.add_argument("--json", action="store_true")
    search.set_defaults(run=guarded(_search))

    show = does.add_parser("show", help="print a statement with its quote, its source and its "
                                        "earlier wordings")
    show.add_argument("job")
    show.add_argument("statement", metavar="ID", help=_ID)
    show.add_argument("--json", action="store_true")
    show.set_defaults(run=guarded(_show))

    chat = does.add_parser(
        "chat", help="print a text that takes statements into a chat with the job's agent",
        description="Print these statements as one text, each with its source and with who wrote "
                    "it. Nothing is sent: paste it into a chat with the job's agent.")
    chat.add_argument("job")
    chat.add_argument("--unread", action="store_true",
                      help="take unread ones along as well, each marked as unread")
    chat.add_argument("statements", nargs="+", metavar="ID", help=_ID)
    chat.set_defaults(run=guarded(_chat))


_ID = "its identifier, as `jobos server statement list` shows it"


@contextlib.contextmanager
def _records(job: str):
    """The server's records, for one command about a job that exists, and the clock of the job."""
    store = Store(run.store_path(paths.prepare(paths.dirs())))
    try:
        store.job(job)
        yield store, clock.of(store, job)
    finally:
        store.close()


def _list(args: argparse.Namespace) -> int:
    if args.days is not None and args.days < 1:
        raise ValueError("--days is a whole number of days, 1 or more")
    with _records(args.job) as (store, by):
        found = store.statements.listed(
            args.job, kind=args.kind, whose=args.whose and " ".join(args.whose.split()),
            standing="unread" if args.unread else None,
            meeting=None if args.meeting is None else store.meeting(args.job, args.meeting),
            since=args.days and store.clock() - args.days * 24 * 3600,
            withdrawn=args.withdrawn)["statements"]
        held = store.statements.held(args.job)
    if args.json:
        print(json.dumps(found, indent=2))
    elif found:
        _print(args.job, by, found)
    elif held["statements"] or held["withdrawn"]:
        print(f"{args.job} has no such statement.")
    else:
        print(f"Nothing is in the memory of {args.job} yet.")
    return 0


def _search(args: argparse.Namespace) -> int:
    words = " ".join(args.words).split()
    with _records(args.job) as (store, by):
        found = store.statements.listed(args.job, words, args.kind)["statements"]
        facts = (store.notes.listed(args.job, words, "fact")[0]
                 if args.kind in (None, "fact") else [])
    if args.json:
        print(json.dumps({"statements": found, "facts": facts}, indent=2))
    elif found or facts:
        _print(args.job, by, found, facts)
    else:
        print(f"Nothing in the memory of {args.job} holds these words.")
    return 0


def _print(job: str, by: clock.Clock, found: list[dict], facts: Iterable[dict] = ()) -> None:
    """Print what a list has: the statements that are accepted, the facts among the notes, and then
    the statements that nobody has checked."""
    checked = [one for one in found if one["standing"] != "unread"]
    unread = [one for one in found if one["standing"] == "unread"]
    lines = _lines([*checked, *unread], by)     # together, so that both have the same columns
    lines[len(checked):len(checked)] = [
        *(f"{note['id']}  a note of the kind fact, {by.date(note['changed'])}  "
          f"{tasks_cli._line(note['title'])}" for note in facts),
        *(["", "Unread: an agent wrote these, and nobody has checked them."] if unread else [])]
    if unread:
        lines.append(f"Accept one with `jobos server statement accept {job} ID`, or all of a "
                     "meeting with `--meeting ID`.")
    for line in lines if lines[0] else lines[1:]:       # no empty line above the first one
        tasks_cli._say(line)
    tasks_cli._say_whose(by)


def _lines(found: list[dict], by: clock.Clock) -> list[str]:
    """Statements as a list has them, one line each: its identifier, its kind, from when it holds,
    whose it is and its text, with what became of it and of its source."""
    names = [tasks_cli._line(one["whose"]) for one in found]
    wide = max([3, *map(len, names)])
    return [f"{one['id']}  {one['kind']:10}  {holds(one, by):16}  {name:{wide}}  "
            f"{tasks_cli._line(one['text'])}{'' if one['withdrawn'] is None else ' (withdrawn)'}"
            f"{_SOURCE.get(one['source_now'], '')}" for one, name in zip(found, names)]


_SOURCE = {"changed": " (its source was changed)", "gone": " (its source is gone)"}


def _show(args: argparse.Namespace) -> int:
    with _records(args.job) as (store, by):
        one = store.statements.one(args.job, args.statement)
    if args.json:
        print(json.dumps(one, indent=2))
        return 0

    def on(moment: float) -> str:
        return by.written(moment, "%Y-%m-%d at %H:%M")

    about = [f"{_kind(one)} of {args.job} from {holds(one, by)}."]
    if one["whose"]:
        about.append(_whose(one))
    about.append("Unread: nobody has checked it." if one["accepted"] is None else
                 f"Accepted on {on(one['accepted'])}.")
    if one["withdrawn"] is not None:
        about.append(f"Withdrawn on {on(one['withdrawn'])}.")
    lines = [one["text"], " ".join(about), ""]
    if one["quote"]:
        document = f", {one['document']}" if one["document"] else ""
        lines += [*(f"    {line}".rstrip() for line in one["quote"].splitlines()), "",
                  f"{heard(one, by)}{document}.",
                  *filter(None, [SINCE.get((one["source"], one["source_now"]))])]
    written = f"Written {BY.get(one['writer'], 'by ' + one['writer'])} on {on(one['recorded'])}."
    for was, then in pairwise([*one["changes"], one]):
        if was["what"] == "corrected":
            lines += [f"{written} Corrected on {on(was['at'])}; until then:".lstrip(),
                      *_earlier(was, then)]
            written = ""
    if written:
        lines.append(written)
    for line in lines:
        tasks_cli._say(tasks_cli._escaped(line))
    tasks_cli._say_whose(by)
    return 0


def _earlier(was: dict, then: dict) -> list[str]:
    """What a statement said before a correction, as far as that has changed it."""
    lines = [was["text"]] if was["text"] != then["text"] else []
    other = [*([f"{_kind(was)}."] if was["kind"] != then["kind"] else []),
             *([_whose(was)] if was["whose"] != then["whose"] else [])]
    return lines + ([" ".join(other)] if other else [])


def _kind(one: dict) -> str:
    """The kind of a statement, at the beginning of a sentence."""
    name = named(one["kind"])
    return f"{'An' if name[0] in 'aeiou' else 'A'} {name}"


def _whose(one: dict) -> str:
    return f"Whose: {one['whose'] or 'nobody'}."


def _chat(args: argparse.Namespace) -> int:
    if len(args.statements) > FOR_CHAT:
        raise ValueError(f"a text for a chat takes {FOR_CHAT} statements at the most")
    with _records(args.job) as (store, by):
        text = for_chat(store, args.job, args.statements, args.unread, by)
    for line in text.split("\n"):
        tasks_cli._say(tasks_cli._escaped(line))
    return 0
