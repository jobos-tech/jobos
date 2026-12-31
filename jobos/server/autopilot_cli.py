"""`jobos server autopilot`: whether a job's agent works the tasks that the person hands to it, and
those that it takes by itself, how far it goes and where, what it is at, and what it needs
(`jobos.server.autopilot`, `jobos.server.taking`).

Like the other managing commands it works on the records directly and does not need the server to be
running. The server sees there what it is to begin and to stop. The switch, what it takes, the
instructions and the folder are set here and nowhere else: behind them stands an agent with a
terminal, and neither the page nor a messenger opens the way to that.

What other people and the agent wrote is printed as `jobos.server.tasks_cli` prints it: as text on
its own lines, with every control character written out.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
from collections.abc import Callable

from jobos import paths
from jobos.server import (autopilot, autopilot_view, clock, later_cli, notes_cli, run, taking,
                          telling_work, workstreams_cli)
from jobos.server.store import Store
from jobos.server.tasks_cli import _asked as _first
from jobos.server.tasks_cli import _line, _quote, _refused, _say, _say_whose, _summary, _when

NAMES = {"instructions": "the instructions", "folder": "the folder",
         "a_day": "how many tasks it takes by itself in a day"}

LINES = 50
"""How many lines of the log are listed without a word on how far back they go."""

ANYBODYS = frozenset(("", "later", "log", "off", "repeats", "stop", "workstreams"))
"""The words that an agent may say as well, and the command without one: they show something or stop
it. Every other word is for the person alone, and so is a new one until it stands here."""

SETS = ("instructions", "instructions_file", "folder", "a_day")
"""The options that set something, whatever word they stand with."""

FROM_HERMES = ("HERMES_SESSION_ID", "HERMES_TURN_LINEAGE")
"""The marks in the environment of what a turn of Hermes Agent 1.1.2 starts, and of what that starts
in its turn: the chat, for a command in its terminal, and one for the Python of its tool
`execute_code` as well, which has not the first."""

NOT_BY_AN_AGENT = ("an agent cannot do this in the person's place: they do it themselves, in a "
                   "terminal of their own or, where it is there, on the page of JobOS or in its "
                   "bot.")

TAKES = {taking.HANDED_OVER: "works only what you hand to it",
         taking.BY_ITSELF: "takes by itself what is work for your agent"}
"""What it does each way."""


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the command to `jobos server`. `guarded` turns what the records refuse into one line on
    the terminal, as it does for the other commands."""
    pilot = actions.add_parser(
        "autopilot", help="have a job's agent work the tasks that you hand to it",
        description="Have your own Hermes agent work the tasks of a job that you hand to it, in "
                    "chats of its own and with all of its tools. It is off until you switch it "
                    "on, and that needs your instructions and a folder. Without a word behind the "
                    "job the command says how it stands, what needs you, what your agent is at and "
                    "what came of the last ten.")
    pilot.add_argument("job")
    _settings(pilot, None)
    pilot.add_argument("--json", action="store_true", help="how it stands, for a program")
    pilot.set_defaults(run=guarded(_stands))
    words = pilot.add_subparsers(metavar="WORD")
    for word, about in (("on", "give the tasks that you hand over to your agent"),
                        ("off", "give it no other one. What it is at goes on to its end")):
        switch = words.add_parser(word, help=about)
        # What stands before the word is kept, because these have no value where they are left out.
        _settings(switch, argparse.SUPPRESS)
        switch.set_defaults(run=guarded(_switch), on=word == "on")
    takes = words.add_parser(
        "takes", help="what it takes: only what you hand to it, or by itself what is work as well")
    takes.add_argument("way", metavar="WAY", choices=taking.WAYS,
                       help=f"{taking.HANDED_OVER}, as it is at first, or {taking.BY_ITSELF}: also "
                            "what colleagues ask from now on and an agent can do without you")
    _a_day(takes, None)
    takes.set_defaults(run=guarded(_takes))
    for word, number, says, about, does in (
            ("work", "TASK", "what you want to say with it",
             "hand a task to your agent, by the number that `jobos server tasks` shows", _work),
            ("answer", "TURN", "your answer; the one word yes to a question about a step is your "
             "yes to that step", "answer the question of a turn", _answer),
            ("stop", "TURN", "", "take the task of a turn from your agent", _stop),
            ("first", "TASK", "", "put a task before all others that wait", _before),
            ("keep", "TASK", "", "say that a task is not for your agent: it gets it only where you "
             "hand it over", _keep),
            ("open", "TASK", "", "open a task again that your agent has done", _open)):
        act = words.add_parser(word, help=about)
        act.add_argument("number", metavar=number)
        if says:
            act.add_argument("words", metavar="WORDS", help=says,
                             nargs="*" if does is _work else "+")
        act.set_defaults(run=guarded(_refused(does)))
    workstreams_cli.add_words(words, guarded, _pilot)
    later_cli.add_words(words, guarded, _pilot)
    ranks = words.add_parser(
        "set", help="set how urgent and how large a task is, which gives it its place among those "
                    "that wait. What a look says of it changes nothing then")
    ranks.add_argument("number", metavar="TASK")
    ranks.add_argument("--priority", choices=taking.URGENCIES)
    ranks.add_argument("--size", choices=taking.SIZES)
    ranks.set_defaults(run=guarded(_refused(_rank)))
    log = words.add_parser(
        "log", help="list what was decided and why, the newest first")
    log.add_argument("--task", type=int, metavar="N", help="only what was decided about this task")
    log.add_argument("--since", type=_ago, metavar="TIME",
                     help="all since so long ago, such as 30m, 12h or 2d. Without it these are the "
                          f"last {LINES}. A line is kept for {autopilot.LOG_DAYS} days")
    log.add_argument("--json", action="store_true", default=argparse.SUPPRESS)
    log.set_defaults(run=guarded(_refused(_log)))
    for word, parser in {"": pilot, **words.choices}.items():
        parser.set_defaults(run=guarded(_not_by_an_agent(word, parser.get_default("run"))))


def _not_by_an_agent(word: str, run: Callable[[argparse.Namespace], int]) -> Callable:
    """The command with this word, refused where a turn of Hermes started it and it is not one of
    `ANYBODYS`. That holds in a chat of the person's own too: what a colleague wrote and the agent
    reads there can ask it for the person's yes. It is no wall: a program can take the marks
    away."""
    def command(args: argparse.Namespace) -> int:
        sets = any(getattr(args, name, None) is not None for name in SETS)
        if (sets or word not in ANYBODYS) and any(map(os.environ.get, FROM_HERMES)):
            raise ValueError(NOT_BY_AN_AGENT)
        return run(args)
    return command


def _settings(parser: argparse.ArgumentParser, default: object) -> None:
    how = parser.add_mutually_exclusive_group()
    how.add_argument("--instructions", metavar="TEXT", default=default,
                     help="how far your agent goes without you, in your own words to it")
    how.add_argument("--instructions-file", metavar="FILE", default=default,
                     help="the same from a file, or from the standard input with -")
    parser.add_argument("--folder", metavar="PATH", default=default,
                        help="the folder in which your agent works in these chats")
    _a_day(parser, default)


def _a_day(parser: argparse.ArgumentParser, default: object) -> None:
    parser.add_argument("--a-day", metavar="N", type=_number, default=default,
                        help=f"how many tasks it takes by itself in a day, 1 to {taking.MOST}, and "
                             f"{taking.A_DAY} at first. What you hand to it does not count")


def _ago(text: str) -> float:
    """How many seconds ago, as it is typed."""
    found = re.fullmatch(r"([1-9]\d{0,4})([smhd])", text)
    if not found:
        raise argparse.ArgumentTypeError(f"{text!r} is no time such as 30m, 12h or 2d")
    return int(found[1]) * {"s": 1.0, "m": 60.0, "h": 3600.0, "d": 86400.0}[found[2]]


def _number(text: str) -> int:
    """How many tasks a day, as it is typed."""
    if text.isdecimal() and 1 <= int(text) <= taking.MOST:
        return int(text)
    raise argparse.ArgumentTypeError(f"{text!r} is no number from 1 to {taking.MOST}")


@contextlib.contextmanager
def _pilot(job: str):
    """The autopilot in the server's records, for one command about a job that exists."""
    store = Store(run.store_path(paths.prepare(paths.dirs())))
    try:
        store.job(job)
        # The server is another process. An answer goes where the task is worked by now.
        store.workstreams.serve(store.autopilot)
        yield store.autopilot
    finally:
        store.close()


def _asked(args: argparse.Namespace) -> dict:
    """What the options set. A folder is kept whole, because the server is started elsewhere."""
    asked = {}
    if args.a_day is not None:
        asked["a_day"] = args.a_day
    if args.instructions is not None:
        asked["instructions"] = args.instructions
    if args.instructions_file is not None:
        asked["instructions"] = notes_cli._text(args.instructions_file)
    if args.folder is not None:
        asked["folder"] = os.path.abspath(os.path.expanduser(args.folder))
    return asked


def _set(pilot, job: str, a_day: int | None = None, **asked) -> list[str]:
    """Set these, and print which of them differ now. -> their names."""
    kept = pilot.store.taking
    before = {**pilot.settings(job), **kept.settings(job)}
    after = {**pilot.set(job, **asked), **kept.set(job, a_day=a_day)}   # the first can refuse
    differ = [name for name in after if before[name] != after[name]]
    if said := ", ".join(NAMES[name] for name in NAMES if name in differ):
        _say(f"Set for {job}: {said}.")
    return differ


def _switch(args: argparse.Namespace) -> int:
    with _pilot(args.job) as pilot:
        turned = "on" in _set(pilot, args.job, on=args.on, **_asked(args))
        folder = pilot.settings(args.job)["folder"]
        works = autopilot_view.WORKS[pilot.store.taking.settings(args.job)["takes"]]
        has = [turn["state"] for turn in pilot.told(args.job)["working"]]
    if not turned:
        _say(f"The autopilot of {args.job} is {'on' if args.on else 'off'} already.")
    elif args.on:
        _say(f"The autopilot of {args.job} is on. {works}, with all of its tools, in {folder}. "
             "Whoever can open your page of JobOS can give your agent work now.")
    else:
        _say(f"The autopilot of {args.job} is off. No task is given to your agent any more."
             f"{_goes_on(len(has) - has.count('waits'), has.count('waits'))}")
    return 0


def _takes(args: argparse.Namespace) -> int:
    with _pilot(args.job) as pilot:
        kept = pilot.store.taking
        before, after = kept.settings(args.job), kept.set(args.job, args.way, args.a_day)
        differs, a_day = (before[name] != after[name] for name in ("takes", "a_day"))
        on = pilot.is_on(args.job)
    does = TAKES[args.way]
    _say(f"The autopilot of {args.job} {does}{'' if differs else ' already'}."
         f"{'' if on else ' It is off, and nothing is worked until it is on.'}")
    if differs and args.way == taking.BY_ITSELF:
        _say("That holds for what colleagues ask from now on. What was there before is worked only "
             "where you hand it over.")
    if a_day:
        _say(f"Set for {args.job}: {NAMES['a_day']}.")
    return 0


def _goes_on(at_work: int, waits: int) -> str:
    """What becomes of the turns that there are when the switch is turned off."""
    said = []
    if at_work:
        said.append("the one that it is at goes on to its end" if at_work == 1 else
                    f"the {at_work} that it is at go on to their end")
    if waits:
        said.append("the one that waits begins when it is on again" if waits == 1 else
                    f"the {waits} that wait begin when it is on again")
    text = ", and ".join(said)
    return f" {text[0].upper()}{text[1:]}." if text else ""


def _work(args: argparse.Namespace) -> int:
    if later_cli.work(args) is not None:
        return 0
    with _pilot(args.job) as pilot:
        turn = pilot.hand_over(args.job, args.number, " ".join(args.words), "command")
        task = pilot.store.tasks.task(args.job, pilot.last_task(args.job, turn))
    _say(f"Handed to your agent, as turn {turn}:")
    _say(_summary(task))
    return 0


def _answer(args: argparse.Namespace) -> int:
    with _pilot(args.job) as pilot:
        made = pilot.answer(args.job, args.number, " ".join(args.words), "command")
        yes, step = pilot.said_yes(args.job, made)
    _say(f"Your answer goes to your agent, as turn {made}."
         f"{' It is your yes to this one step:' if yes else ''}")
    if yes:
        _quote(step)
    return 0


def _stop(args: argparse.Namespace) -> int:
    with _pilot(args.job) as pilot:
        pilot.stop(args.job, args.number, "command")
        task = pilot.last_task(args.job, args.number)
    _say(f"Turn {args.number} is stopped, and task {task} is yours again.")
    return 0


def _before(args: argparse.Namespace) -> int:
    with _pilot(args.job) as pilot:
        turn = pilot.store.taking.first(args.job, args.number, "command")
        task = pilot.last_task(args.job, turn)
    _say(f"Task {task} goes before the others, as turn {turn}.")
    return 0


def _keep(args: argparse.Namespace) -> int:
    with _pilot(args.job) as pilot:
        pilot.store.taking.keep(args.job, args.number, "command")
    _say(f"Task {args.number} is yours. Your agent gets it only where you hand it over.")
    return 0


def _rank(args: argparse.Namespace) -> int:
    with _pilot(args.job) as pilot:
        holds = pilot.store.taking.rank(args.job, args.number, "command", args.priority, args.size)
    _say(f"Set for task {args.number}: priority {holds['urgency']}, size {holds['size']}.")
    return 0


def _log(args: argparse.Namespace) -> int:
    with _pilot(args.job) as pilot:
        if args.task is not None:
            pilot.store.tasks.task(args.job, args.task)     # refuses one that is not there
        since = {} if args.since is None else {"since": pilot.store.clock() - args.since}
        lines = pilot.log(args.job, -1 if since else LINES, args.task, **since)
        by = clock.of(pilot.store, args.job)
    if args.json:
        print(json.dumps(lines, indent=2))
        return 0
    if not lines:
        asked = args.task is not None or since
        _say(f"The log of {args.job} has no {'such line' if asked else 'line yet'}.")
        return 0
    tasks = [f"task {line['task']}" if line["task"] else "" for line in lines]
    wide = max(map(len, tasks))
    for line, task in zip(lines, tasks):
        _say(f"{_when(line['at'], by)}  {task:{wide}}  {_line(line['says'])}"
             f"{telling_work.beside(line['agent_says'])}")
    _say_whose(by)
    return 0


def _open(args: argparse.Namespace) -> int:
    with _pilot(args.job) as pilot:
        tasks = pilot.store.tasks
        task = tasks.task(args.job, args.number)
        closed = task["state"] == "closed"
        if closed:
            tasks.mine(args.job, args.number, "command")
    _say(f"Task {task['id']} is open {'again, and it is yours' if closed else 'already'}.")
    return 0


def _stands(args: argparse.Namespace) -> int:
    asked = _asked(args)
    with _pilot(args.job) as pilot:
        if asked:
            if args.json:
                raise ValueError("--json says how it stands, and sets nothing")
            if not _set(pilot, args.job, **asked):
                _say(f"Nothing to change for {args.job}: it is all set so.")
            return 0
        kept, told = pilot.settings(args.job), pilot.store.taking.told(args.job)
        by = clock.of(pilot.store, args.job)
    if args.json:
        print(json.dumps({**kept, **told}, indent=2))
        return 0
    command = f"`jobos server autopilot {args.job}"
    _say(" ".join(_timed(says, at, by) for says, at in autopilot_view.how(args.job, told)))
    _say()
    if kept["instructions"]:
        _say("Instructions:")
        _quote(kept["instructions"])
    else:
        _say(f"Instructions: none. {command} --instructions TEXT` sets them.")
    _say(f"Folder: {kept['folder']}" if kept["folder"] else
         f"Folder: none. {command} --folder PATH` sets it.")
    if not kept["on"]:
        _say()
        _say(f"With both, {command} on` switches it on: your own Hermes agent then works the tasks "
             "that you hand to it, in chats of its own and with all of its tools.")
    asks = {turn["how"] == "needs" for turn in told["needs"]}
    ways = [f"{command} answer TURN WORDS` answers a question."] * (True in asks) + [
        f"{command} work TASK` hands a task over again, and `jobos server task {args.job} TASK "
        "--done` closes it."] * (False in asks)
    for heading, turns, does in (
            ("It needs you:", told["needs"], ways),
            ("Your agent has:", [turn for turn in told["working"] if turn["state"] != "waits"],
             [f"{command} stop TURN` takes a task from your agent."]),
            ("What waits, in the order in which it begins:", told["waits"],
             [f"{command} first TASK` puts one before the others, and {command} set TASK "
              "--priority PRIORITY --size SIZE` says how urgent and how large it is.",
              f"{command} keep TASK` says that one is not for your agent."]),
            ("What came of the last ones:", told["came"],
             [f"{command} open TASK` opens a task again."])):
        if turns:
            _say()
            _say(heading)
            for place, turn in enumerate(turns, 1):
                number = f"Turn {turn['turn']}, task" if turn["turn"] else "Task"
                _say(f"  {f'{place}. ' if turns is told['waits'] else ''}{number} "
                     f"{turn['task']}{_of(turn)}: {_first(turn['asks'])}")
                (_say_place if turns is told["waits"] else say_turn)(turn, by)
            for line in does:
                _say(f"  {line}")
    if told["needs"] or told["working"] or told["came"]:
        _say_whose(by)
    return 0


def _of(turn: dict) -> str:
    """Who asked for the task of a turn, and where. A chat of two has the name of the other one."""
    who, where = _line(turn["from"]), _line(turn["where"])
    return f"{f' of {who}' if who else ''}{f' in {where}' if where not in ('', who) else ''}"


def _say_place(one: dict, by: clock.Clock) -> None:
    """Print since when a task waits and what gives it its place, under the line that names it."""
    _say(f"    {_line(_timed(one['says'], one['at'], by))}")
    _say(f"    Priority {one['urgency']}, size {one['size']}"
         f"{', by ' + one['by'] if one['by'] else ''}{', as you set it' if one['own'] else ''}."
         f"{' You put it first.' if one['first'] else ''}")


def say_turn(turn: dict, by: clock.Clock) -> None:
    """Print how a turn stands and what was said in it, under the line that names it. The words are
    those of `Autopilot.told`, which the page has as well."""
    _say(f"    {_line(_timed(turn['says'], turn['at'], by))}")
    for detail in turn["details"]:
        _say(f"    {detail['about']}:")
        for words in detail["words"]:
            _quote(words)
    if turn["title"]:
        _say(f"    Its chat in Hermes: {_line(turn['title'])}")


def say_task(job: str, task: int, pilot: dict, by: clock.Clock) -> None:
    """Print what `Autopilot.at` has of a task: the newest turn at it, and what can be done."""
    turn, command = pilot["turn"], f"`jobos server autopilot {job}"
    _say()
    if turn:
        say_turn(turn, by)
    number = turn["turn"] if turn else ""
    for can, says in (("answer", f"{command} answer {number} WORDS` answers it."),
                      ("stop", f"{command} stop {number}` takes it from your agent."),
                      ("work", f"{command} work {task}` has your agent work it.")):
        if can in pilot["can"]:
            _say(says)


def _timed(says: str, at: float | None, by: clock.Clock) -> str:
    return says if at is None else says.replace("{at}", _when(at, by))
