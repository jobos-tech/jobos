"""`jobos server statement`: what was decided, promised and left open in a job, read from the
server's records and written into them.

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
from pathlib import Path
from typing import Iterable

from jobos import paths
from jobos.hermes_plugin import clock as plugin_clock
from jobos.server import clock, drafts_cli, notes_cli, run, tasks_cli, transcribe, which_job
from jobos.server.notes import NotesError, is_day
from jobos.server.statements import KINDS, latest, wording_of
from jobos.server.statements_api import (BY, FOR_CHAT, SINCE, day_of, for_chat, heard, holds,
                                         named)
from jobos.server.store import Store

_ID = "its identifier, as `jobos server statement list` shows it"


class _Parser(notes_cli._Parser):
    """A parser that takes the text of `correct`, which may be left out, after the options too."""

    late = "text"


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the commands to `jobos server`. `guarded` turns what the records refuse into one line on
    the terminal, as it does for the other commands."""
    statement = actions.add_parser(
        "statement", help="write down, list, accept and correct what was decided, promised and "
                          "left open in a job")
    does = statement.add_subparsers(dest="statement_action", metavar="ACTION", required=True,
                                    parser_class=_Parser)

    add = does.add_parser(
        "add", help="write down a statement",
        description="Write down one sentence, or two, on what was decided, promised or left open, "
                    "and print the identifier. It is accepted, because you have written it. "
                    "Without a source it is what you know, for a day. One from a meeting or a "
                    "document needs the words there that it rests on, and is refused where they "
                    "do not stand there.")
    add.add_argument("job")
    add.add_argument("--kind", required=True, choices=KINDS)
    add.add_argument("--whose", metavar="NAME",
                     help="who decided, promised or asked it, or is to do it; me is you")
    source = add.add_mutually_exclusive_group()
    source.add_argument("--meeting", metavar="ID", help="the meeting that it is from")
    source.add_argument("--document", metavar="ID",
                        help="the document that it is from, a note of the job")
    add.add_argument("--quote", metavar="WORDS",
                     help="the words of the meeting or of the document that it rests on, three at "
                          "least and none left out")
    add.add_argument("--at", metavar="TIME",
                     help="which place of the meeting is meant where the words were said more than "
                          "once, as a line of its transcript begins: 10:26:41, or \"10:26:41 "
                          "them\"")
    add.add_argument("--day", help="from which day on it holds, such as 2026-03-12 (default: "
                                   "today, and for a document the day on which it was added)")
    add.add_argument("text", metavar="TEXT")
    add.set_defaults(run=guarded(_add))

    listing = does.add_parser(
        "list", help="list the statements, the newest first",
        description="List the statements of a job: those that you have written, accepted or "
                    "corrected, and then the unread ones, which an agent wrote and nobody has "
                    "checked, each the newest first.")
    which_job.may_be_left_out(listing)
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

    accept = does.add_parser(
        "accept", help="accept statements that an agent wrote",
        description="Accept single statements, or every unread one of a meeting, of a document or "
                    "of a day, and print each one that was accepted.")
    accept.add_argument("job")
    accept.add_argument("statements", nargs="*", metavar="ID", help=_ID)
    accept.add_argument("--meeting", metavar="ID", help="every unread one from this meeting")
    accept.add_argument("--document", metavar="ID", help="every unread one from this document")
    accept.add_argument("--day", help="every unread one of this day, such as 2026-03-14")
    accept.set_defaults(run=guarded(_accept))

    correct = does.add_parser(
        "correct", help="give a statement another text, kind or name, and accept it",
        description="Give a statement another text, another kind or another name, and accept it. "
                    "Its quote and its source stay, and what it said before is kept with it.")
    correct.add_argument("job")
    correct.add_argument("statement", metavar="ID", help=_ID)
    correct.add_argument("--kind", choices=KINDS)
    correct.add_argument("--whose", metavar="NAME", help="whose it is; me is you")
    correct.add_argument("text", nargs="?", metavar="TEXT")
    correct.set_defaults(run=guarded(_correct))

    for name, does_it, about in (
            ("withdraw", _withdraw, "take a statement out of every list, and keep it"),
            ("restore", _restore, "bring back a statement that was withdrawn"),
            ("remove", _remove, "remove a statement for good, with what it said before, the words "
                                "of the replies that rest on it and what was prepared for a "
                                "meeting from it")):
        one = does.add_parser(name, help=about)
        one.add_argument("job")
        one.add_argument("statement", metavar="ID", help=_ID)
        one.set_defaults(run=guarded(does_it))

    chat = does.add_parser(
        "chat", help="print a text that takes statements into a chat with the job's agent",
        description="Print these statements as one text, each with its source and with who wrote "
                    "it. Nothing is sent: paste it into a chat with the job's agent.")
    chat.add_argument("job")
    chat.add_argument("--unread", action="store_true",
                      help="take unread ones along as well, each marked as unread")
    chat.add_argument("statements", nargs="+", metavar="ID", help=_ID)
    chat.set_defaults(run=guarded(_chat))


@contextlib.contextmanager
def _records(job: str):
    """The server's records, for one command about a job that exists, and the clock of the job. What
    the notes refuse is raised as an error that `guarded` prints as one line."""
    store = Store(run.store_path(paths.prepare(paths.dirs())))
    try:
        store.job(job)
        yield store, clock.of(store, job)
    except NotesError as error:
        raise ValueError(str(error)) from None
    finally:
        store.close()


def _add(args: argparse.Namespace) -> int:
    if args.at is not None and args.meeting is None:
        raise ValueError("--at says which place of a meeting is meant, so it goes with --meeting")
    given = {"kind": args.kind, "text": args.text, "whose": args.whose, "quote": args.quote}
    with _records(args.job) as (store, by):
        root = store.path.parent        # the server's data directory (`run.store_path`)
        # The person quotes the words that the source has now.
        if args.meeting is not None:
            meeting = store.meeting(args.job, args.meeting)
            # Where it has none, the empty text is refused with why it has none.
            body = {"meeting": args.meeting,
                    "wording": transcribe.wording(store, root, meeting) or ""}
            given.update({"day": args.day, **_place(args.at, store, root, meeting)})
        elif args.document is not None:
            note = store.notes.note(args.job, args.document)
            body = {"document": args.document, "wording": wording_of(note["text"])}
            given["day"] = args.day
        else:
            body = {"day": str(by.date(store.clock())) if args.day is None else args.day}
        began = store.clock()
        [answer] = store.statements.write(args.job, {**body, "statements": [given]}, root, by,
                                          person=True)["answers"]
    [(outcome, one)] = answer.items()
    if outcome == "refused":
        raise ValueError(one["message"])
    if outcome == "written":
        print(one["id"])
    elif one["withdrawn"] is not None:
        print(f"{one['id']} is there already, and withdrawn. `jobos server statement restore "
              f"{args.job} {one['id']}` brings it back.")
    elif one["accepted"] >= began:
        # An agent had written it before, and what the person says is accepted at once.
        print(f"{one['id']} is there already, and is accepted now.")
    else:
        print(f"{one['id']} is there already.")
    return 0


def _place(text: str | None, store: Store, root: Path, meeting: dict) -> dict:
    """The place of a meeting that `--at` names: its moment, and its side where that is given. The
    time is read by the rule by which the agent's tools read one, up to the last line of the
    transcript."""
    if text is None:
        return {}
    words = text.split()
    side = words.pop() if words and words[-1] in ("me", "them") else None
    by = plugin_clock.given(meeting["job"], clock.answer(store, meeting["job"], store.clock()))
    turns = (transcribe.published(store, root, meeting) or {}).get("turns") or []
    # A transcript has a blank before the offset of a time that comes twice, and ISO 8601 has none.
    return {"at": by.within("".join(words), meeting["start"], latest(meeting, turns)),
            "side": side}


def _accept(args: argparse.Namespace) -> int:
    ways = [bool(args.statements), args.meeting is not None, args.document is not None,
            args.day is not None]
    if ways.count(True) != 1:
        raise ValueError("name what is accepted in one way: by its identifiers, or with --meeting, "
                         "--document or --day")
    if args.day is not None and not is_day(args.day):
        raise ValueError("--day is a date that exists, written YYYY-MM-DD")
    with _records(args.job) as (store, by):
        kept = store.statements
        if args.statements:
            # Each is looked up first, so that one with a wrong identifier accepts none.
            found = [kept.one(args.job, one) for one in dict.fromkeys(args.statements)]
        else:
            found = kept.listed(
                args.job, standing="unread", document=args.document,
                meeting=None if args.meeting is None else store.meeting(args.job, args.meeting))[
                "statements"]
        if args.day is not None:
            found = [one for one in found if day_of(one, by) == args.day]
        # What an agent writes from here on stays unread, because it is named nowhere.
        accepted = kept.accept(args.job, [one["id"] for one in found], "command")
    if not accepted:
        print("There is nothing unread there.")
        return 0
    found = sorted((one for one in found if one["id"] in accepted),
                   key=lambda one: (one["at"], one["id"]), reverse=True)
    print(f"Accepted {len(found)} statement{'' if len(found) == 1 else 's'}:")
    for line in _lines(found, by):
        tasks_cli._say(line)
    tasks_cli._say_whose(by)
    return 0


def _correct(args: argparse.Namespace) -> int:
    said = {"kind": args.kind, "whose": args.whose, "text": args.text}
    with _records(args.job) as (store, _):
        was = store.statements.one(args.job, args.statement)
        one = store.statements.correct(args.job, args.statement, said, "command")
    if any(one[key] != was[key] for key in said):
        print(f"Corrected {one['id']}. The earlier wording is kept with it.")
    elif was["accepted"] is None:
        print(f"{one['id']} says this already. It is accepted now.")
    else:
        print(f"{one['id']} says this already, so nothing was changed.")
    return 0


def _withdraw(args: argparse.Namespace) -> int:
    with _records(args.job) as (store, _):
        was = store.statements.one(args.job, args.statement)
        one = store.statements.withdraw(args.job, args.statement, "command")
    if was["withdrawn"] is not None:
        print(f"{one['id']} is withdrawn already, so nothing was changed.")
        return 0
    text = tasks_cli._line(one["text"])
    # Another sentence follows, so a text that ends as none is given an end.
    end = "." if text[-1].isalnum() else ""
    tasks_cli._say(f"Withdrew {one['id']}: {text}{end} The agent does not find it any more, and "
                   f"`jobos server statement restore {args.job} {one['id']}` brings it back.")
    return 0


def _restore(args: argparse.Namespace) -> int:
    with _records(args.job) as (store, _):
        was = store.statements.one(args.job, args.statement)
        one = store.statements.restore(args.job, args.statement, "command")
    if was["withdrawn"] is None:
        print(f"{one['id']} is not withdrawn, so nothing was changed.")
    else:
        tasks_cli._say(f"Brought back {one['id']}: {tasks_cli._line(one['text'])}")
    return 0


def _remove(args: argparse.Namespace) -> int:
    with _records(args.job) as (store, _):
        one = store.statements.remove(args.job, args.statement)
        unsettled = store.unsettled()
    tasks_cli._say(f"Removed {one['id']} of {args.job} for good: {tasks_cli._line(one['text'])}")
    print("".join(f"{line}\n" for line in drafts_cli.losing(one, "this")), end="")
    if unsettled:
        print("What it said can still be read in the files of the records, because another program "
              "had them open. JobOS tries again at the next deletion and when the server next "
              "starts.")
    return 0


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
