"""`jobos client reader ...`: the person switches the reader of their chats on and off, sees how
it goes, and checks what it needs.

The reader itself is a worker of `jobos client run` (`jobos.client.reader.run`). These commands
set its switch and tell what it kept of its last pass. None of them prints a word of a page.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import re
import sys
import time
from collections import Counter
from collections.abc import Sequence
from dataclasses import asdict

from jobos import paths, replies_place
from jobos.client import describe, pairing
from jobos.client.reader import run, teams
from jobos.client.reader.browser import BrowserError, ChromeUse

_KIND = re.compile(r"[a-z]+(?:-[a-z]+)*")
"""The form in which the application names the kinds of its sections. One of another form is
counted and not named: it could be a word of the person's."""

_CHATS = {"two": "two people", "group": "group", "meeting": "meeting", "": "not known"}
"""How the check names each kind of chat that `teams.about` tells apart."""


def add_parser(actions: argparse._SubParsersAction) -> None:
    """Register `jobos client reader` among the actions of the client."""
    reader = actions.add_parser(
        "reader", help="the reader of your work chats, which makes a task of each new message")
    verbs = reader.add_subparsers(dest="verb", metavar="VERB", required=True)

    on = verbs.add_parser("on", help="read your chats from now on, while the client runs")
    on.add_argument("--name", action="append", required=True, metavar="NAME",
                    help="the name that the chats show for you, by which your own messages are "
                         "known, and the one by which colleagues call you; give the option again "
                         "for each further name")
    on.set_defaults(run=_on)

    off = verbs.add_parser("off", help="read nothing any more")
    off.set_defaults(run=_off)

    status = verbs.add_parser("status", help="show whether the reader is on, and what its last "
                                             "pass was")
    status.add_argument("--json", action="store_true")
    status.set_defaults(run=_status)

    check = verbs.add_parser("check", help="see whether this computer has what the reader needs")
    check.add_argument("--page", action="store_true",
                       help="look at the page of the chats as well, and say how much is there "
                            "without a word of it")
    check.add_argument("--json", action="store_true")
    check.set_defaults(run=_check)


def _browser(dirs: paths.Dirs) -> ChromeUse:
    """The way into the browser for the job that this computer is paired for. The check of a
    computer that is not paired yet goes by no job."""
    known = pairing.load(dirs)
    return ChromeUse("" if known is None else str(known.job.get("slug", "")), dirs=dirs)


def _on(args: argparse.Namespace) -> int:
    dirs = paths.prepare(paths.dirs())
    known = pairing.load(dirs)
    if known is None:
        print("jobos: this computer is not paired, so there is no server for what the reader "
              "reads. Pair it with: jobos client join SERVER CODE", file=sys.stderr)
        return 1
    before = run.switch(dirs)
    try:
        switched = run.switch_on(dirs, args.name)
    except ValueError as error:
        print(f"jobos: {error}", file=sys.stderr)
        return 2
    print("The reader is on: each message that somebody sends you from now on becomes a task, "
          "and older ones are context.")
    if before.since:
        print("It was on before, and counts from now: what was sent until now and is not read "
              "yet becomes no task.")
    print("It works while `jobos client run` runs, and looks once a minute.")
    # It goes by the label of the entry in the menu of a chat (`teams_scripts.MARK_UNREAD`).
    print("It opens a chat to read it, and marks one that was unread as unread again. It can do "
          "that only where Teams is in English: in another language the chat stays marked as read.")
    print("The daily pass of an agent, where one is on, is given the beginning of each message "
          "that JobOS set aside, unless you keep the pass from the screens.")
    print(f"Your own messages are known by the name {_names(switched)}. A colleague whose name "
          "is written the same would be taken for you.")
    for line in _shorter(switched.names):
        print(line)
    found = _browser(dirs).describe()
    if found["error"]:
        print(f"The reader cannot work yet: {found['message']}\n"
              "`jobos client reader check` looks again.")
    replies_place.offer(dirs, known)
    return 0


def _off(args: argparse.Namespace) -> int:
    dirs = paths.dirs()
    if not run.switch(dirs).on:
        print("The reader is not switched on.")
        return 0
    run.switch_off(dirs)
    print("The reader is off. It stops within ten seconds and closes its tab in Chrome.")
    return 0


def _status(args: argparse.Namespace) -> int:
    dirs = paths.dirs()
    switched, last = run.switch(dirs), run.last_pass(dirs)
    if args.json:
        print(json.dumps({**asdict(switched), "last_pass": last}, indent=2))
        return 0
    if switched.on:
        print(f"The reader is on since {_at(switched.since / 1000)}. Your own messages are known "
              f"by the name {_names(switched)}.")
        for line in _shorter(switched.names):
            print(line)
        whose = pairing.whose_pause(dirs)
        until = pairing.ends_at(whose)
        if until is not None:
            print(f"The client is paused until {describe.moment(until, time.time())}, so nothing "
                  "is read until then.")
        elif whose is not None:
            print("The client is paused, so nothing is read until `jobos client resume`.")
        if last is None:
            print("No pass has been made yet. The reader works while `jobos client run` runs.")
    else:
        print("The reader is off. Switch it on with: jobos client reader on --name NAME")
    if last is not None:
        print("\n".join(_told(last)))
    return 0


def _told(last: dict) -> list[str]:
    """What a pass was, in sentences."""
    said = [f"The last pass ended at {_at(last['at'])} and took {last['seconds']:g} seconds."]
    if last["ok"]:
        said.append(f"The list had {_many(last['rows'], 'chat')}: {_were(last['read'])} read, "
                    f"{last['failed']} could not be read, and {_were(last['skipped'])} left for "
                    "a later pass.")
        said.append(f"It delivered {_many(last['messages'], 'message')}, and the server filed "
                    f"{_many(last['filed'], 'task')} and closed {last['closed']}.")
    else:
        said.append(f"It read nothing ({last['error']}): {last['detail']}")
    if last["restored"] or last["lost"]:
        said.append(f"Unread marks that it took: {last['restored']} given back, {last['lost']} "
                    "lost.")
    frames = last["frames"]
    if frames.get("asked"):
        said.append(f"Frames of the reader's tab since it began: {frames['asked']} asked, "
                    f"{frames['late']} late, the slowest {frames['worst']:g} seconds.")
    return said


def _check(args: argparse.Namespace) -> int:
    dirs = paths.prepare(paths.dirs())
    browser = _browser(dirs)
    if args.page:
        try:
            return _check_page(browser, dirs, args.json)
        except KeyboardInterrupt:
            print()     # below the sign that the terminal wrote for the Ctrl-C
            print("jobos: the check was ended before it was done.", file=sys.stderr)
            return 1
    found = browser.describe()
    if args.json:
        print(json.dumps(found, indent=2))
        return 1 if found["error"] else 0
    if found["program"]:
        version = (f"version {found['version']}" if found["version"]
                   else "and its version is not known")
        print(f"The browser tool is {found['program']}, {version}.")
    print(f"The reader takes chrome-use {found['minimum']} or newer.")
    print(f"Chrome is {'' if found['connected'] else 'not '}connected.")
    if found["error"]:
        print(f"The reader cannot work yet: {found['message']}")
        return 1
    print("This computer has what the reader needs.")
    return 0


def _check_page(browser: ChromeUse, dirs: paths.Dirs, as_json: bool) -> int:
    """Say what the page shows in numbers, and what keeps the reader from reading it. It is for
    the day on which the reader finds nothing any more: what a person with an account sees in
    these numbers tells somebody without one what the application has changed.

    The tab is found or made as a pass does it, and no chat is opened. A new caller of the
    browser tool closes the tabs of the one before, so this takes a running client's reader its
    tab. While the reader is on, the tab made here therefore stays, and the next pass finds it.
    """
    page, problem, stays = run.Page(browser), None, False
    try:
        with run.lease(browser.directory):
            try:
                page.ready()
            finally:
                stays = run.switch(dirs).on
                if not stays:
                    with contextlib.suppress(BrowserError):
                        browser.end()
    except BrowserError as error:
        problem = error
    shapes = {} if page.seen is None else _shapes(page.seen)
    if as_json:
        print(json.dumps({"error": problem.code if problem else "",
                          "message": problem.message if problem else "", **shapes}, indent=2))
    elif shapes:
        sections = ", ".join(f"{kind} {count}" for kind, count in shapes["sections"].items())
        chats = ", ".join(f"{_CHATS[kind]} {count}" for kind, count in shapes["kinds"].items())
        print(f"The page is the application's: {_yes(shapes['application'])}\n"
              f"The page is hidden: {_yes(shapes['hidden'])}\n"
              f"Rows in the list of chats: {shapes['rows']}\n"
              f"Rows with an id of the form that the reader takes: {shapes['ids']}\n"
              f"Rows that are drawn unread: {shapes['unread']}\n"
              f"Sections of the list: {sections or 'none'}\n"
              f"Kinds of chats: {chats}")
    if problem and not as_json:
        print(f"The reader cannot read this page: {problem.message}")
        if problem.code == "signed_out" and not stays:
            print("The reader is off, so its tab is closed again. Sign in to Teams in a tab of "
                  "your own.")
    return 1 if problem else 0


def _shapes(seen: dict) -> dict:
    """What a look at the page (`teams.look`) gave, in numbers and in yes and no. Each kind of
    chat has its number, also where that is 0: a page whose ids have changed their form shows it
    by the number of those that are not known."""
    rows = seen["rows"]
    sections = Counter(_section(row["section"]) for row in rows)
    chats = Counter(teams.about(row["id"])["kind"] for row in rows)
    return {"application": teams.place("https://" + seen["host"]) == teams.APPLICATION,
            "hidden": seen["visibility"] == "hidden", "rows": len(rows),
            "ids": sum(teams.SAFE_ID.fullmatch(row["id"]) is not None for row in rows),
            "unread": sum(bool(row["unread"]) for row in rows),
            "sections": dict(sorted(sections.items())),
            "kinds": {kind: chats[kind] for kind in _CHATS}}


def _section(kind: str) -> str:
    if not kind:
        return "without one"
    return kind if _KIND.fullmatch(kind) else "another"


def _shorter(names: Sequence[str]) -> list[str]:
    """What it costs that one of the person's names has several words and none of the others is a
    part of it, and the command that mends it. Empty where that is not so.

    In a group a message is for the person where one of these names stands in it, and nobody who
    calls them by a part of their name says the whole.
    """
    parts = [{word.strip(",.") for word in name.casefold().split()} for name in names]
    if not any(len(whole) > 1 and not any(part < whole for part in parts) for whole in parts):
        return []
    given = " ".join(f'--name "{name}"' for name in names)
    return ["A question in a group that calls you by a shorter name is set aside. If colleagues "
            f"do that, give that name as well: jobos client reader on {given} --name SHORTER",
            "It counts anew then: what was sent until then and is not read yet becomes no task."]


def _names(switched: run.Switch) -> str:
    return " or ".join(f'"{name}"' for name in switched.names)


def _at(moment: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(moment))


def _many(count: int, what: str) -> str:
    return f"{count} {what}{'' if count == 1 else 's'}"


def _were(count: int) -> str:
    return f"{count} {'was' if count == 1 else 'were'}"


def _yes(so: bool) -> str:
    return "yes" if so else "no"
