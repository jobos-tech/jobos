"""`jobos server bot`: the bot of a job in Telegram (`jobos.server.bot`), connected, looked at and
taken away, and the people who may use it.

Like the other managing commands these work on the records directly and do not need the server to be
running. A server that runs finds in the records what they changed. `connect` talks to Telegram
itself, because the server knows nothing of a bot before it has an owner.

The token of a bot is asked for and is no word of a command: the list of running programs and the
history of a shell keep those. A terminal does not show it, and what comes on the standard input of
`connect` in the place of a terminal is the token first and then the answers to its questions, each
on a line.
"""

from __future__ import annotations

import argparse
import getpass
import json
import sys
import time
import warnings

from jobos import autostart, paths
from jobos.server import clock, live, run, running, which_job
from jobos.server.bot import connecting, menu, people
from jobos.server.bot import live as live_bot
from jobos.server.bot.bots import Bots
from jobos.server.bot.connecting import Connecting
from jobos.server.bot.feature import ROLES, TITLES, Person
from jobos.server.bot.tasks import told_elsewhere
from jobos.server.refused import Refused
from jobos.server.store import Store

GUIDE = """\
A bot in Telegram for {name}

What this bot shows and what you write to it goes through Telegram, and Telegram can read it. If
your work must not go there, do not connect one: JobOS works the same without it.

  1  In Telegram, open the chat with @BotFather and send it /newbot.
  2  Answer its two questions: any name, and a second one that ends in "bot".
  3  Copy the token that it gives you, a number, a colon and about 35 letters and digits.

The bot has to be for JobOS alone. One that another program reads does not work here."""

PEOPLE = {role: TITLES[role].lower() for role in reversed(ROLES)}


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the commands to `jobos server`. `guarded` turns what the records refuse into one line on
    the terminal, as it does for the other commands."""
    bot = actions.add_parser("bot", help="the bot of a job in Telegram, and who may use it")
    bots = bot.add_subparsers(dest="bot_action", metavar="ACTION", required=True)

    connect = bots.add_parser(
        "connect", help="connect a bot that you make with Telegram's @BotFather",
        description="Connect a bot of your own to a job. The command says how one is made, asks "
                    "for its token, and waits a quarter of an hour for you to press Start in it. "
                    "Where its input is no terminal, the first line is the token and the ones "
                    "after it are the answers.")
    connect.add_argument("job")
    connect.set_defaults(run=guarded(_connect))

    status = bots.add_parser("status", help="which bot a job has, and whether it works")
    which_job.may_be_left_out(status)
    status.add_argument("--json", action="store_true")
    status.set_defaults(run=guarded(_status))

    those = bots.add_parser(
        "people", help="who may use the bot and as what, and who wrote to it",
        description="List who may use the bot of a job, and who wrote to it in the last seven days "
                    "and has no role. With a person and --role that one gets the role: "
                    "owner hands the bot over, admin lets others in and turns the switches, "
                    "subscriber sees what the bot shows, and maintenance sees whether the "
                    "computers record and nothing of what was recorded.")
    those.add_argument("job")
    those.add_argument("person", nargs="?", metavar="PERSON",
                       help="somebody of the list, by the name or the @name that it has for them")
    change = those.add_mutually_exclusive_group()
    change.add_argument("--role", choices=list(PEOPLE), help="what this person is from now on")
    change.add_argument("--remove", action="store_true", help="take this person off the bot")
    those.add_argument("--yes", action="store_true", help="hand the bot over without a question")
    those.add_argument("--json", action="store_true")
    those.set_defaults(run=guarded(_people), refuse=those.error)

    leave = bots.add_parser("disconnect", help="take the bot of a job away, with its people")
    leave.add_argument("job")
    leave.add_argument("--yes", action="store_true", help="without a question")
    leave.set_defaults(run=guarded(_disconnect))


def _records() -> tuple[paths.Dirs, Store]:
    dirs = paths.prepare(paths.dirs())
    return dirs, Store(run.store_path(dirs))


# connect

def _connect(args: argparse.Namespace) -> int:
    dirs, store = _records()
    try:
        connecting.free(store, args.job)
        terminal = _terminal()
        terminal.say(GUIDE.format(name=store.job(args.job)["name"]))
        there = Connecting(store, dirs, args.job, _token())
        try:
            terminal.say()
            terminal.say(f"Open {there.link} and press Start there. This waits for you for a "
                         "quarter of an hour.")
            owner = _owner(there)
            if owner is None:
                print("Nobody said that it is them, so no bot was connected. Begin again with: "
                      f"jobos server bot connect {args.job}")
                return 1
            there.confirm(owner)
        finally:
            there.close()
        bots = Bots(store, dirs)
        try:
            there.welcome(bots, owner)
        finally:
            bots.end()
        replies = told_elsewhere(store, dirs, there.job)
        model = live.Listener(store, dirs, run.settings(dirs)).model(there.job)
    finally:
        store.close()
    print(f"@{there.name} is the bot of {there.job} now, and {_named(owner)} is its owner. Others "
          "press Start in it too, and you are asked on your phone what they may see.")
    for said in filter(None, (replies, model)):
        print(said)
    _say_whether_it_runs(dirs)
    return 0


def _token() -> str:
    """The token, which a terminal does not show while it is typed or pasted."""
    if sys.stdin is None:
        raise ValueError("there is nobody to ask for the token")
    if not sys.stdin.isatty():
        return sys.stdin.readline()
    try:
        with warnings.catch_warnings():
            # `getpass` warns before it reads from a terminal that goes on showing what is typed.
            warnings.simplefilter("error", getpass.GetPassWarning)
            return getpass.getpass("\nThe token (it is not shown): ")
    except getpass.GetPassWarning:
        raise ValueError("this terminal would show the token while you type it: put it into a file "
                         "and give that to the command as its input, with < FILE") from None
    except (KeyboardInterrupt, EOFError):
        raise ValueError("no token was given, so nothing was connected") from None


def _owner(there: Connecting) -> Person | None:
    """Who presses Start and is the person at this terminal, None where nobody has said so in time
    or the person gives up."""
    until, said = time.monotonic() + connecting.LASTS, ""
    try:
        while (left := until - time.monotonic()) > 0:
            try:
                wrote = there.look(int(min(connecting.LOOK, left)))
            except Refused as refused:
                if refused.code != "no_telegram":
                    raise
                if said != str(refused):
                    print(f"{refused}. It is tried again.", flush=True)
                said = str(refused)
                time.sleep(min(PAUSE, max(0.0, left)))
                continue
            for person in wrote:
                if _yes(f"{_named(person)} wrote to the bot. Is that you? [Y/n]", True):
                    return person
                print("Then somebody else is waited for.", flush=True)
    except (KeyboardInterrupt, EOFError):
        print()
    return None


PAUSE = 5.0
"""Seconds before Telegram is asked again after it was not reached."""


# status

def _status(args: argparse.Namespace) -> int:
    dirs, store = _records()
    try:
        store.job(args.job)
        bot, by = store.people.bot(args.job), clock.of(store, args.job)
        listed = store.people.all(args.job)
        token = bool(people.token(dirs, args.job))
        nameless = live_bot.nameless(store, args.job)
    finally:
        store.close()
    runs = running.runs(dirs)
    if args.json:
        print(json.dumps(bot and {
            "job": bot.job, "bot": bot.name, "connected_at": bot.connected_at, "token": token,
            "server_runs": runs, "well_at": bot.well_at, "failed_at": bot.failed_at,
            "failure": bot.failure, "people": len(listed)}, indent=2))
        return 0
    if bot is None:
        print(f"{args.job} has no bot in Telegram. Connect one with: jobos server bot connect "
              f"{args.job}")
        return 0
    print(f"@{bot.name} is the bot of {args.job} since {by.written(bot.connected_at, _MINUTE)}.")
    print(_works(bot, token, runs, by))
    if nameless:
        print(f"{live_bot.NAMELESS} Set it with: jobos server job set {args.job} --person "
              "\"YOUR NAME\"")
    counts = [f"{number} {PEOPLE[role]}" for role in PEOPLE
              if (number := sum(person.role == role for person in listed))]
    print(f"On it: {', '.join(counts)}. Who they are: jobos server bot people {args.job}")
    if by.said():
        print(by.said())
    return 0


_MINUTE = "%Y-%m-%d %H:%M"


def _works(bot: people.Bot, token: bool, runs: bool | None, by: clock.Clock) -> str:
    """Whether a bot answers, in a sentence."""
    if not token:
        return (f"It does not work: its token is gone. Take it away with `jobos server bot "
                f"disconnect {bot.job}`, and connect it again.")
    if runs is False:
        return ("It answers nobody, because the server does not run. Start it with: "
                f"{autostart.start_with('server')}")
    if bot.failed_at is not None:
        return f"It does not work since {by.written(bot.failed_at, _MINUTE)}: {bot.failure}."
    if bot.well_at is None:
        return "The server has not asked Telegram for its messages yet."
    return f"It works. Telegram last answered at {by.written(bot.well_at, _MINUTE)}."


# people

def _people(args: argparse.Namespace) -> int:
    changes = args.role is not None or args.remove
    if changes != (args.person is not None):
        args.refuse("a PERSON needs --role or --remove, and each of these a PERSON")
    dirs, store = _records()
    try:
        store.job(args.job)
        bot = store.people.bot(args.job)
        if bot is None:
            raise ValueError(f"{args.job} has no bot in Telegram; connect one with "
                             f"`jobos server bot connect {args.job}`")
        if changes:
            return _changed(store, args)
        listed, strangers = store.people.all(args.job), store.people.strangers(args.job)
        by = clock.of(store, args.job)
    finally:
        store.close()
    if args.json:
        print(json.dumps({
            "people": [{"number": one.number, "name": one.name, "at": one.at, "role": one.role,
                        "blocked": one.blocked} for one in listed],
            "wrote": [one._asdict() for one in strangers]}, indent=2))
        return 0
    print(f"On @{bot.name}:")
    wide = max(len(_named(one)) for one in [*listed, *strangers])
    for one in listed:
        print(f"  {_named(one):{wide}}  {TITLES[one.role]}"
              f"{', has blocked the bot' if one.blocked else ''}")
    if strangers:
        print("Wrote to it in the last seven days, and has no role:")
        for one in strangers:
            print(f"  {_named(one):{wide}}  {by.written(one.last_at, _MINUTE)}")
        print(f"Let one of them in with: jobos server bot people {args.job} NAME --role "
              "subscriber")
    return 0


def _changed(store: Store, args: argparse.Namespace) -> int:
    """Give somebody a role, or take them off. The person at this terminal has the records, so they
    may do what the owner of the bot may."""
    listed = store.people.all(args.job)
    if args.remove:
        one = _found(listed, args.person)
        store.people.give(args.job, "owner", one.number, None)
        print(f"{_named(one)} is not on the bot any more.")
        return 0
    one = _found([*listed, *store.people.strangers(args.job)], args.person)
    if args.role == "owner":
        before = next(person for person in listed if person.role == "owner")
        if one.number == before.number:
            print(f"{_named(one)} is the owner already.")
            return 0
        if one.number not in {person.number for person in listed}:
            raise ValueError(f"{_named(one)} is not on the bot yet; give them another role first")
        if not args.yes and not _agreed(
                f"Hand the bot over to {_named(one)}? {_named(before)} is an admin then, and "
                "cannot take it back. [y/N]"):
            print("Nothing was changed.")
            return 1
        menu.told_role(store, args.job, store.people.hand_over(args.job, "owner", one.number))
        menu.told_role(store, args.job, store.people.person(args.job, before.number))
        print(f"{_named(one)} is the owner of the bot now, and {_named(before)} is an admin.")
        return 0
    had = store.people.person(args.job, one.number)
    now = store.people.give(args.job, "owner", one.number, args.role)
    if had and had.role == now.role:
        print(f"{_named(one)} is {people.AS[now.role]} already.")
        return 0
    menu.told_role(store, args.job, now)
    print(f"{_named(one)} is {people.AS[now.role]} on the bot now, and is told so there.")
    return 0


def _found(those: list, name: str):
    """The one of `those` whom a person means: by the name or the @name, and by Telegram's number
    where two have one name."""
    wanted = " ".join(name.split()).casefold()
    found = [one for one in those if wanted in (
        one.name.casefold(), f"@{one.at}".casefold() if one.at else "", str(one.number))]
    if not found:
        raise ValueError(f"nobody on the list is called {name}")
    if len(found) > 1:
        raise ValueError(f"{len(found)} on the list are called {name}; name one of them by the "
                         f"number: {', '.join(str(one.number) for one in found)}")
    return found[0]


# disconnect

def _disconnect(args: argparse.Namespace) -> int:
    dirs, store = _records()
    try:
        store.job(args.job)
        bot, listed = store.people.bot(args.job), store.people.all(args.job)
        if bot is None:
            connecting.disconnect(store, dirs, args.job)    # a token that was left behind goes
            print(f"{args.job} has no bot in Telegram.")
            return 0
        others = len(listed) - 1
        if not args.yes and not _agreed(
                f"Take @{bot.name} away from {args.job}? "
                + (f"Its {others} other {'person' if others == 1 else 'people'} cannot use it any "
                   "more then. " if others else "") + "[y/N]"):
            print("Nothing was changed.")
            return 1
        connecting.disconnect(store, dirs, args.job)
    finally:
        store.close()
    print(f"{args.job} has no bot any more, and its token is deleted here. What the bot has sent "
          "stays in the chats. To delete the bot itself, send /deletebot to @BotFather.")
    return 0


# What several of them use

def _terminal():
    from jobos.setup import Terminal
    return Terminal()


def _yes(question: str, default: bool) -> bool:
    """What the person answers. In the place of a terminal the next line of the standard input is
    the answer, and where there is none `EOFError` is raised."""
    if _terminal().interactive():
        answer = _terminal().line(question)
    else:
        print(question, flush=True)
        answer = sys.stdin.readline() if sys.stdin is not None else ""
        if not answer:
            raise EOFError
    answer = answer.strip().lower()
    return default if not answer else answer in ("y", "yes")


def _agreed(question: str) -> bool:
    """Whether the person says yes to what takes something away. No answer is none."""
    try:
        return _yes(question, False)
    except (KeyboardInterrupt, EOFError):
        print()
        return False


def _named(one: Person | people.Stranger) -> str:
    """Somebody by the name that they gave themselves, and by the one that is theirs alone."""
    name = one.name or "Somebody without a name"
    return f"{name} (@{one.at})" if one.at else name


def _say_whether_it_runs(dirs: paths.Dirs) -> None:
    if running.runs(dirs) is False:
        print(f"The bot answers once the server runs: {autostart.start_with('server')}")
