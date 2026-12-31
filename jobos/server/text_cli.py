"""`jobos server search`, `activity` and `text`: when words stood on the recorded screens of a job
or were said in its meetings, what stood on the screens in a stretch of time, and how far they are
read.

Like the other managing commands they work on the server's records directly. They need no server
that runs, and one that does goes on taking recordings meanwhile. `jobos.server.text_search` finds
the answers, and with `--json` a command prints what the owner's request of the same name answers
(`jobos.server.text_api`). What was said is found by `jobos.server.said_search`. `search` prints it
under what stood on the screens, or alone with `--said`, and then `--json` gives the answer of the
request `said`.

What stood on a screen can be anything, as can what somebody said, and a computer gives itself its
name. All of it is printed the way `tasks_cli` prints the words of a chat: control characters are
written out, so that nothing in them drives the terminal, and a line of a screen or of a transcript
stands deeper than the lines of the command's own.

The times are those of the job's clock (`jobos.server.clock`). `search` and `activity` say whose
clock that is also where they print no time, because the stretch that was asked for is read by it.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import re
import time
from itertools import pairwise

from jobos import paths
from jobos.server import (clock, digest, engines, run, said_search, tasks_cli, text_api,
                          text_engines, text_search, timeline, transcribe, unattended, which_job)
from jobos.server.meetings import nearest
from jobos.server.store import Client, Store, StoreError
from jobos.server.text_search import GIVEN, MOST

QUOTED = " " * 4
"""What stands before a line of a screen or of a transcript."""

SCREENS = ("stood on the screen", "screen", "showed")
MEETINGS = ("came up in meetings", "transcript", "has")
"""What the first line of an answer to a search says of the words: that they were found, or that no
such thing has them."""

_PLAIN = re.compile(r"[A-Za-z0-9_][A-Za-z0-9_.-]*")
"""A name that every shell takes as it is, and that no command takes for an option."""


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the commands to `jobos server`. `guarded` turns what the records refuse into one line on
    the terminal, as it does for the other commands."""
    search = actions.add_parser(
        "search", help="find when words stood on the recorded screens or were said in meetings",
        description="Find when words stood on the screens of a job's recorded computers and, under "
                    "that, when they were said in its meetings, the newest first. All of the words "
                    "have to have stood on one screen at the same time, or to have been said in "
                    f"one meeting with {said_search.TOGETHER} seconds at most from one to the "
                    "next. A word is also found inside of a longer one, whatever its case.")
    search.add_argument("job")
    search.add_argument("words", nargs="+", metavar="WORD")
    kind = search.add_mutually_exclusive_group()
    kind.add_argument("--screens", action="store_true", help="only what stood on the screens")
    kind.add_argument("--said", action="store_true", help="only what was said in the meetings")
    search.add_argument("--app", metavar="NAME",
                        help="only what stood on the screens while an application with NAME in its "
                             "name was in front, whatever its case")
    _name_a_stretch(search, "everything that was recorded")
    search.add_argument("--limit", type=int, default=GIVEN, metavar="N",
                        help=f"how many places of each kind to show, from 1 to {MOST} (default: "
                             f"{GIVEN})")
    search.add_argument("--next", metavar="X",
                        help="show the older places, after an answer that named this word; with "
                             "--said those of the meetings, and else those of the screens")
    search.add_argument("--json", action="store_true",
                        help="print the answer for a program: with --said the one for the "
                             "meetings, and else the one for the screens")
    search.set_defaults(run=guarded(_refused(_search)), refuse=search.error)

    activity = actions.add_parser(
        "activity", help="tell what stood on the recorded screens in a stretch of time",
        description="Tell what stood on the screens of a job's recorded computers in a stretch of "
                    "time, in the order of time. A row marked = stood there when a window came to "
                    "the front, and one marked + was first seen later.")
    which_job.may_be_left_out(activity)
    activity.add_argument("--app", metavar="NAME",
                          help="only the times at which an application with NAME in its name was "
                               "in front, whatever its case")
    _name_a_stretch(activity, "the last hour")
    activity.add_argument("--json", action="store_true")
    activity.set_defaults(run=guarded(_refused(_activity)), refuse=activity.error)

    text = actions.add_parser(
        "text", help="say how far the words on the recorded screens are read",
        description="Say what the words on the recorded screens are read with, or why they are "
                    "not read, and for a job how many of its recordings are.")
    text.add_argument("job", nargs="?")
    text.add_argument("--json", action="store_true")
    text.set_defaults(run=guarded(_refused(_text)))


def _name_a_stretch(parser: argparse.ArgumentParser, otherwise: str) -> None:
    """Add the words with which `jobos server delete` names a stretch and a computer."""
    stretch = parser.add_mutually_exclusive_group()
    stretch.add_argument("--last", metavar="DURATION",
                         help="the stretch from this long ago to now, such as 15m, 90s or 2h "
                              f"(default: {otherwise})")
    stretch.add_argument("--from", dest="begin", metavar="MOMENT",
                         help="the stretch from this moment on, given as for "
                              "`jobos server frame --at`: in the job's time, or with an offset "
                              "as in 2026-03-14T10:17+00:00")
    stretch.add_argument("--day", help="a day such as 2026-03-14, today or yesterday")
    parser.add_argument("--to", dest="end", metavar="MOMENT",
                        help="with --from: where the stretch ends, in the job's time, or with an "
                             "offset as in 2026-03-14T10:17+00:00 (default: now)")
    parser.add_argument("--client", metavar="COMPUTER",
                        help="only this computer, by its name or its identifier")


def _refused(function):
    """Have what a question cannot be printed as one line: it is raised anew as an error that
    `guarded` prints so."""
    def command(args: argparse.Namespace) -> int:
        try:
            return function(args)
        except text_search.TextError as error:
            raise ValueError(str(error)) from None
    return command


def _search(args: argparse.Namespace) -> int:
    if not 1 <= args.limit <= MOST:
        raise ValueError(f"--limit is a whole number from 1 to {MOST}")
    if args.said and args.app is not None:
        args.refuse("--app is about the screens, and does not go with --said")
    # What a program is given is the answer of one request, and a word that goes on is of one
    # search. Each is of the one for the screens where `--said` does not name the other.
    screens = not args.said
    meetings = args.said or not (args.screens or args.json or args.next is not None
                                 or args.app is not None)
    now, dirs = int(time.time()), paths.dirs()
    with tasks_cli._records(args.job) as store:
        by = clock.of(store, args.job)
        first, last = _stretch(args, now, by) or (None, None)
        settings, clients = run.command_settings(dirs), _asked_for(store, args)
        asked = (" ".join(args.words), first, last, clients, args.limit, args.next)
        if args.json and screens:
            return _print(text_api.found(store, args.job, settings, *asked, args.app, now))
        if meetings:
            said = said_search.search(store, dirs.data, args.job, settings, *asked)
        if args.json:
            return _print(said)
        if screens:
            found = text_search.search(store, args.job, *asked, args.app)
            # Without a stretch the search is about everything, and the numbers are asked for from
            # 1970 on, because without one they are about the last days.
            read = text_search.progress(store, args.job, settings, now, first or 0, last, clients,
                                        windows=args.app is not None)
        names, stands = _names(store, args.job), store.screen_text.state()
    if screens:
        _say_screens(args, found, read, names, stands, settings, by, first, last)
    if screens and meetings:
        tasks_cli._say()
    if meetings:
        _say_meetings(args, said, names, by, first, last)
    tasks_cli._say_whose(by)
    return 0


def _say_screens(args: argparse.Namespace, found: dict, read: dict, names: dict[str, str],
                 stands: dict | None, settings: dict, by: clock.Clock, first: int | None,
                 last: int | None) -> None:
    """Print when the words stood on the screens, how far these are read, and how to see the first
    of the places."""
    places = found["places"]
    tasks_cli._say(_heading(args, found, by, first, last, *SCREENS))
    if places:
        tasks_cli._say()
    for place in places:
        # Why it comes last although it can be the newest: it is JobOS's own page.
        itself = "  (itself)" if place["own"] else ""
        tasks_cli._say(f"{by.span(place['from'], place['to'])}  {names[place['client']]}  "
                       f"{tasks_cli._line(place['title'])}{itself}")
        for line in place["lines"]:
            tasks_cli._say(QUOTED + tasks_cli._line(line["text"]))
        if place["more_lines"]:
            tasks_cli._say(f"{QUOTED}({_cli()._counted(place['more_lines'], 'more line')})")
    if places:
        tasks_cli._say()
    if found["next"]:
        tasks_cli._say(f"There are older ones: ask again with --screens --next {found['next']}")
    if read["reading"]["sentence"]:
        tasks_cli._say(text_engines.standing(settings, stands, by))
    for name, numbers, its in _by_name(read, names):
        tasks_cli._say(_how_far(name, numbers, its, args.job, settings, by, first is not None))
        if its.get("unnoted"):
            tasks_cli._say(_without_a_log(name, its["unnoted"], by))
    if places:
        # A name can be one that a shell would take apart, and one that two computers share.
        client = places[0]["client"]
        named = names[client] if _PLAIN.fullmatch(names[client]) else client
        tasks_cli._say("See the first of these screens with:")
        tasks_cli._say(f"jobos server frame {args.job} --client {named} --at "
                       f"{_moment(places[0]['at'], by)}")


def _say_meetings(args: argparse.Namespace, said: dict, names: dict[str, str], by: clock.Clock,
                  first: int | None, last: int | None) -> None:
    """Print when the words were said, how many meetings have no transcript or only a part of one,
    and how to read the first of the meetings that were found."""
    places = said["places"]
    tasks_cli._say(_heading(args, said, by, first, last, *MEETINGS))
    if places:
        tasks_cli._say()
    for place in places:
        tasks_cli._say(f"{by.span(place['from'], place['to'])}  {names[place['client']]}  "
                       f"{place['meeting']}")
        turns = [{**turn, "text": " ".join(turn["text"].split())} for turn in place["turns"]]
        for line in transcribe.lines({"turns": turns}, by):
            tasks_cli._say(QUOTED + tasks_cli._escaped(line))
        if place["more_turns"]:
            tasks_cli._say(f"{QUOTED}({_cli()._counted(place['more_turns'], 'more turn')})")
    if places:
        tasks_cli._say()
    if said["next"]:
        tasks_cli._say(f"There are older ones: ask again with --said --next {said['next']}")
    meetings, without, part, going, until = (said["missing"][key] for key in (
        "meetings", "without", "in_part", "open", "open_until"))
    none, silent = without - part, going - len(until)
    within = " in that time" if first is not None else ""
    if not meetings and not going:
        tasks_cli._say(f"No meetings are found for {_whose(args)}{within or ' yet'}.")
    if none:
        tasks_cli._say(f"{none} of {_cli()._counted(meetings, 'meeting')}{within} "
                       f"{'has' if none == 1 else 'have'} no transcript. "
                       f"Why: jobos server meetings {args.job}")
    if part:
        tasks_cli._say(f"Some words of {_cli()._counted(part, 'meeting')}{within} are not there "
                       "yet, and are searched once they are. What they wait for: "
                       f"jobos server meetings {args.job}")
    # A person reads these in the middle of a call, and also a minute after it has ended.
    goes_on = f"of {_whose(args)}{within} may still be going on, and"
    if until:
        many, are, least = (("A meeting", "is", "") if len(until) == 1 else
                            (f"{len(until)} meetings", "are", " at least"))
        tasks_cli._say(f"{many} {goes_on} {are} searched up to "
                       f"{by.written(nearest(until[0]), '%H:%M')}{least}. Later words are searched "
                       "once they are there.")
    if silent:
        many, their = ("A meeting", "its") if silent == 1 else (f"{silent} meetings", "their")
        tasks_cli._say(f"{many} {goes_on} none of {their} words are there yet. They are searched "
                       f"once they are. What they wait for: jobos server meetings {args.job}")
    if places:
        tasks_cli._say("Read the first of these meetings with:")
        tasks_cli._say(f"jobos server transcript {args.job} {places[0]['meeting']}")


def _activity(args: argparse.Namespace) -> int:
    if args.last is args.begin is args.day is args.end is None:
        args.last = "1h"
    now = int(time.time())
    with tasks_cli._records(args.job) as store:
        by = clock.of(store, args.job)
        first, last = _stretch(args, now, by)
        settings, clients = run.command_settings(paths.dirs()), _asked_for(store, args)
        answer = _told(store, args.job, settings, first, last, now, by, clients, args.app)
        names, stands = _names(store, args.job), store.screen_text.state()
    if args.json:
        return _print(answer)
    unnoted = [_without_a_log(names[its["client"]], its["unnoted"], by)
               for its in answer["reading"]["computers"] if its.get("unnoted")]
    if not answer["reading"]["computers"]:
        tasks_cli._say(_nobody(args.job))
    elif not answer["text"] and not unnoted:
        # Of a few seconds the digest does not say that nothing was recorded, or that it is now, and
        # it never lists the pictures that still wait for their reading.
        recorded, coming = (any(its.get(key) for its in answer["reading"]["computers"])
                            for key in ("recorded", "coming"))
        tasks_cli._say("What was recorded in that time is not read yet." if recorded
                       else digest.COMING if coming else "Nothing was recorded in that time.")
    else:
        for row in filter(None, answer["text"].split("\n")):
            tasks_cli._say(tasks_cli._escaped(row))
        for sentence in unnoted:
            tasks_cli._say(sentence)
    if answer["reading"]["sentence"]:
        tasks_cli._say()
        tasks_cli._say(text_engines.standing(settings, stands, by))
    tasks_cli._say_whose(by)
    return 0


def _alone(dirs: paths.Dirs) -> bool:
    """Whether nobody is at this computer (`unattended.now`), as far as a server knows it that keeps
    its records here. Without records there is none, and a newer JobOS can have written them."""
    records = run.store_path(dirs)
    if records.exists():
        with contextlib.suppress(StoreError), contextlib.closing(Store(records)) as store:
            return unattended.now(store, dirs)
    return False


def _text(args: argparse.Namespace) -> int:
    dirs = paths.dirs()
    settings = run.command_settings(dirs)
    if args.job is None:
        if args.json:
            engine, sentence = text_engines.choose(settings)
            return _print({"engine": text_engines.named(engine) if engine else None,
                           "sentence": sentence})
        tasks_cli._say(text_engines.standing(settings, None, clock.by_zone("", None),
                                             alone=_alone(dirs)))
        return 0
    with tasks_cli._records(args.job) as store:
        by = clock.of(store, args.job)
        read = text_search.progress(store, args.job, settings, int(time.time()))
        names, stands = _names(store, args.job), store.screen_text.state()
        alone = unattended.now(store, dirs)
    if args.json:
        return _print(read)
    tasks_cli._say(text_engines.standing(settings, stands, by, alone=alone))
    if not read["computers"]:
        tasks_cli._say(_nobody(args.job))
    days = text_search.back_days(settings)
    since = "in the last " + ("day" if days == 1 else f"{days} days")
    computers = _by_name(read, names)
    wide = max((len(name) for name, _, _ in computers), default=0)
    for name, numbers, its in computers:
        tasks_cli._say(f"{name:{wide}}  {_counts(numbers, its, since, args.job, settings)}")
    if stands and stands["sentence"]:       # Since when that is so is the one time printed here.
        tasks_cli._say_whose(by)
    return 0


# What is asked for

def _cli():
    # The module of the commands imports this one, so it is looked up when it is needed.
    from jobos.server import cli
    return cli


def _stretch(args: argparse.Namespace, now: int, by: clock.Clock) -> tuple[int, int] | None:
    """The stretch that a command names by the clock of the job, cut at now, and None where it names
    none."""
    if args.end is not None and args.begin is None:
        args.refuse("--to goes with --from")
    if args.last is args.begin is args.day is None:
        return None
    return _cli()._asked_stretch(args, now, by, cut=True)


def _asked_for(store: Store, args: argparse.Namespace) -> list[str] | None:
    """The pairings that `--client` names, and None where it is not given."""
    return _cli()._computer(args.client, _paired(store, args.job)) if args.client else None


def _paired(store: Store, job: str) -> list[Client]:
    return [client for client in store.clients() if client.job == job]


def _told(store: Store, job: str, settings: dict, first: int, last: int, now: int,
          by: clock.Clock, clients: list[str] | None, app: str | None = None) -> dict:
    """What stood on the screens in a stretch, as the request `activity` answers it
    (`text_api.told`), with the text by the clock of the job.

    One text has one offset from UTC for all of its times, and does not say which. So a stretch in
    which the clock changes is asked for in two, and the two texts stand under each other. A line
    above each says from when to when it goes, with the offset. A text in which a time comes twice
    has that line as well."""
    whole = text_api.told(store, job, settings, first, last, now, by.offset(first) // 60, clients,
                          app)
    parts = list(pairwise([first, *by.turns(first, last), last]))
    if len(parts) == 1 and not by.twice(first) and not by.twice(last - 1):
        return whole
    told = []
    for begins, ends in parts:
        text = text_api.told(store, job, settings, begins, ends, now, by.offset(begins) // 60,
                             clients, app)["text"]
        if text:
            # With its last second and not its end, which can be the moment at which the clock
            # changes and shows another time already.
            told.append(f"{by.span(begins, ends - 1, sure=True)}:\n{text}")
    return {**whole, "text": "\n".join(told)}


# What is said

def _print(answer: dict) -> int:
    print(json.dumps(answer, indent=2))
    return 0


def _names(store: Store, job: str) -> dict[str, str]:
    """What each pairing of a job is called: by the name of its computer, with the identifier where
    two computers share the name."""
    paired = _paired(store, job)
    stands = timeline.computers(paired)
    shared = {client.name: {stands[one.id] for one in paired if one.name == client.name}
              for client in paired}
    return {client.id: tasks_cli._line(client.name)
            + (f" ({client.id})" if len(shared[client.name]) > 1 else "") for client in paired}


def _by_name(read: dict, names: dict[str, str]) -> list[tuple[str, dict, dict]]:
    """The computers of `text_search.progress`, by their names: for each its name, its numbers and
    what `reading` has of it."""
    return sorted(((names[its["client"]], numbers, its) for numbers, its in
                   zip(read["computers"], read["reading"]["computers"])), key=lambda one: one[0])


def _whose(args: argparse.Namespace) -> str:
    """Whose screens or meetings a search is about: those of a computer or of the job."""
    return tasks_cli._line(args.client) if args.client else args.job


def _heading(args: argparse.Namespace, found: dict, by: clock.Clock, first: int | None,
             last: int | None, came: str, thing: str, had: str) -> str:
    """The first line of an answer to a search: how often the words were found. `came`, `thing` and
    `had` are the words for the kind of the search, `SCREENS` or `MEETINGS`."""
    words = " ".join(args.words).split()
    said = engines._and([f'"{tasks_cli._line(word)}"' for word in words])
    together = " together" if len(words) > 1 else ""
    within = f' with "{tasks_cli._line(args.app)}" in front' if args.app is not None else ""
    within += f" from {by.span(first, last)}" if first is not None else ""
    count = len(found["places"])
    if not count:
        return (f"No {'older ' if args.next else ''}{thing} of {_whose(args)} {had} {said}"
                f"{together}{within}.")
    stood = f"{said} {came}{together}"
    # The places that show JobOS's own page stand behind the others, however new they are. Those of
    # meetings are never of that kind.
    kinds = {place.get("own", False) for place in found["places"]}
    last = ", JobOS's own page last" if len(kinds) > 1 else ""
    if args.next:
        return f"Older times at which {stood}{within}, the newest first{last}:"
    if found["next"]:
        many, newest = ("once", "") if count == 1 else (f"{count} times", f" {count}")
        return f"{stood} more than {many}{within}. The newest{newest}{last}:"
    if count == 1:
        return f"{stood} once{within}:"
    return f"{stood} {count} times{within}, the newest first{last}:"


def _how_far(name: str, numbers: dict, its: dict, job: str, settings: dict, by: clock.Clock,
             within: bool) -> str:
    """The sentence after a search that says how far the screen of a computer is read. `within` says
    whether the search was about a stretch."""
    if not numbers["recordings"]:
        return (f"What {name} records now shows here within about ten minutes."
                if its.get("coming") else
                f"Nothing was recorded of {name} in that time." if within
                else f"Nothing is recorded of {name} yet.")
    if its["read_from"] is None and its["skipped"]:
        return f"The screen of {name} is not read: {_left_out(job, settings)}."
    missing = [(numbers[key], one if numbers[key] == 1 else many) for key, one, many in (
        ("waiting", "that waits", "that wait"),
        ("in_part", "that is read in part", "that are read in part"),
        ("failed", "that could not be read", "that could not be read"),
        ("passed_over", "that will not be read", "that will not be read")) if numbers[key]]
    said = [f"{count} {how}" for count, how in missing]
    if missing:
        count, how = missing[0]
        said[0] = f"{_cli()._counted(count, 'recording')} {how}"
    if its["read_from"] is None:
        return (f"The screen of {name} is not read: there {'is' if missing[0][0] == 1 else 'are'} "
                f"{engines._and(said)}.")
    return (f"The screen of {name} is read from {by.span(its['read_from'], its['read_to'])}"
            f"{', but for ' + engines._and(said) if said else ''}.")


def _without_a_log(name: str, unnoted: list[list[float]], by: clock.Clock,
                   app: bool = True) -> str:
    """The sentence that says where the log of a computer does not reach over what was recorded: the
    longest such time, and how many others there are. `app` says whether one application was asked
    for."""
    begins, ends = max(unnoted, key=lambda one: one[1] - one[0])
    others = len(unnoted) - 1
    return (f"Nothing is noted of the windows of {name} from {by.span(begins, ends)}"
            f"{' and for ' + _cli()._counted(others, 'other time') if others else ''}"
            f"{', so `--app` finds nothing there' if app else ''}.")


def _counts(numbers: dict, its: dict, since: str, job: str, settings: dict) -> str:
    """What the line of a computer says of its recordings."""
    if its["skipped"]:
        return f"not read: {_left_out(job, settings)}"
    if not numbers["recordings"]:
        return ("what it records now shows here within about ten minutes" if its.get("coming")
                else f"no recording {since}")
    said = ", ".join(f"{numbers[key]} {how}" for key, how in (
        ("read", "read"), ("in_part", "read in part"), ("waiting", "waiting"),
        ("failed", "that could not be read"), ("passed_over", "that will not be read"))
        if numbers[key])
    wordless = f"; {numbers['wordless']} without a word" if numbers["wordless"] else ""
    return f"{_cli()._counted(numbers['recordings'], 'recording')} {since}: {said}{wordless}"


def _left_out(job: str, settings: dict) -> str:
    """Which setting leaves a computer out of the reading."""
    if job in text_engines._texts(text_engines.options(settings), "skip_jobs"):
        return "`screen_text.skip_jobs` in the server's settings names the job"
    return "`screen_text.skip_computers` in the server's settings names it"


def _nobody(job: str) -> str:
    return (f"No computer is paired for {job} yet. Make a pairing code with: jobos server invite "
            f"{job}")


def _moment(at: float, by: clock.Clock) -> str:
    """A moment as `jobos server frame --at` takes it, to the thousandth of a second. It is one word
    also for a time that comes twice, which has its offset."""
    exact = f".{by.at(at).microsecond // 1000:03}"
    return by.written(at, f"%Y-%m-%dT%H:%M:%S{exact}").replace(" ", "")
