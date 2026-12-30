"""`jobos server tasks`, `task`, `dismiss` and `reader`: whose each message of a job's chats is,
what was set aside and why, and how the reading of those chats goes, read from the server's
records.

Like the other managing commands they work on the records directly and do not need the
server to be running. A reader on a work computer delivers the messages, the job's agent
stores the drafts through the owner's addresses, and these commands show both, close what
needs no reply and bring back what was set aside. `jobos.server.tasks` has the rules.

The words of a message and of a draft come from other people and from a model, and so do
the name of a conversation, of a file and of a computer. They are printed as text and
nothing else. Every control character is written out as an escape, so that nothing in them
drives the terminal. Whatever is quoted in lines stands `QUOTED` deep, deeper than any line
of the commands' own, so that a line of a message is never taken for one, and a name
stands on the one line it is printed in.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import sys
import time
import unicodedata
from collections.abc import Iterable

from jobos import paths
from jobos.server import clock, run, tasks
from jobos.server.store import Store

QUOTED = " " * 8
"""What stands before every line that is quoted of a message or of a draft. A line of the
commands' own begins with fewer spaces."""

FIRST = 80
"""How many characters of its message the line of a task shows."""

EVENTS = 20
"""How many events of a job's readers `jobos server reader` shows, the newest."""

WIDEST = 40
"""How wide a column of the list gets at the most. What is longer moves the rest of its line."""

DAY = 24 * 3600

HEADINGS = (("Yours", ("ready", "yours")), ("With your agent", ("working",)),
            ("You wait for", ("waiting",)), ("New", ("new",)), ("Closed", ("closed",)))
"""The headings of the list in their order, each with the states of the tasks that stand under it.
What is set aside stands under `REASONS`. The page has the same words for all of this
(`pagefiles/tasks.js`)."""

REASONS = {
    "own_words": ("You answered in your own words", "you answered in your own words",
                  "you answered in your own words"),
    "no_reply": ("No reply needed", "needs no reply", "need no reply"),
    "short": ("Only a word or two", "is only a word or two", "are only a word or two"),
    "not_named": ("You are not named", "does not name you", "do not name you")}
"""Why a task is set aside: the heading, and what is said behind the number of such tasks, for one
and for more. What JobOS guessed comes first, and last what is most of it."""

WHY = {"sent": "its draft was sent", "answered": "you answered it in your own words",
       "dismissed": "it was dismissed", "done": "it is done",
       "replaced": "the message was edited, and its new version is a task of its own",
       "gone": "its author deleted the message", "no_reply": "it needs no reply",
       "own_words": "you answered in your own words", "not_named": "it does not name you",
       "short": "it is only a word or two"}
"""Why a task is set aside or closed, said of that task."""

_CHAT = {"all": "every message is yours.", "named": "only messages that name you are yours.",
         "none": "no message becomes a task."}

_SENT = {"same": "sent as it was written",
         "respaced": "sent with other spaces, line breaks or capitals",
         "quoted": "not sent: the message was answered in other words"}

_EVENTS = {"mark_lost": "an unread mark was lost", "incomplete": "messages may be missing",
           "stuck": "cannot be read", "failing": "the reader keeps failing",
           "working": "the reader works again"}


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the commands to `jobos server`. `guarded` turns what the records refuse into one
    line on the terminal, as it does for the other commands."""
    listing = actions.add_parser(
        "tasks", help="list the messages of a job's chats under headings that say whose they "
                      "are, each with the draft that is ready to be sent")
    listing.add_argument("job")
    listing.add_argument("--state", choices=("open", *tasks.STATES),
                         help="only the tasks of this state (default: open, which is all "
                              "that are neither set aside nor closed)")
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(run=guarded(_refused(_tasks)))

    one = actions.add_parser("task", help="show a task: its message, what was said before "
                                          "and after it, and its drafts; or change whose it is")
    one.add_argument("job")
    one.add_argument("task", metavar="ID", help="its number, as `jobos server tasks` shows it")
    change = one.add_mutually_exclusive_group()
    change.add_argument("--mine", action="store_true",
                        help="make the task yours, also one that was set aside or closed")
    change.add_argument("--chat", choices=tasks.FOLLOWS,
                        help="which messages of its chat are for you from then on: all of them, "
                             "only those that name you, or none")
    one.add_argument("--json", action="store_true")
    one.set_defaults(run=guarded(_refused(_task)))

    dismiss = actions.add_parser("dismiss", help="close a task that needs no reply")
    dismiss.add_argument("job")
    dismiss.add_argument("task", metavar="ID",
                         help="its number, as `jobos server tasks` shows it")
    dismiss.add_argument("--note", metavar="TEXT", default="",
                         help="a sentence to keep with the task")
    dismiss.add_argument("--json", action="store_true")
    dismiss.set_defaults(run=guarded(_refused(_dismiss)))

    reader = actions.add_parser("reader", help="say how the reading of a job's chats goes "
                                               "on each computer")
    reader.add_argument("job")
    reader.add_argument("--json", action="store_true")
    reader.set_defaults(run=guarded(_refused(_reader)))


def _refused(function):
    """Have what the records of tasks refuse printed as one line: it is raised anew as an
    error that `guarded` prints so."""
    def command(args: argparse.Namespace) -> int:
        try:
            return function(args)
        except tasks.TasksError as error:
            raise ValueError(str(error)) from None
    return command


@contextlib.contextmanager
def _records(job: str):
    """The server's records, for one command about a job that exists."""
    store = Store(run.store_path(paths.prepare(paths.dirs())))
    try:
        store.job(job)
        yield store
    finally:
        store.close()


def _tasks(args: argparse.Namespace) -> int:
    state = args.state or "open"
    with _records(args.job) as store:
        by = clock.of(store, args.job)
        found = store.tasks.tasks(args.job, state)
        aside = store.tasks.aside(args.job)
    groups = _grouped(found, state, str(by.date(time.time())))
    if args.json:
        print(json.dumps([task for _, tasks in groups for task in tasks], indent=2))
        return 0
    if not found:
        _say(f"No task of {args.job} is {'set aside' if state == 'aside' else state}.")
    lines = _lines(found)
    for heading, under in groups:
        _say(heading)
        for task in under:
            _say(lines[task["id"]])
            # A task has the words of a draft exactly while it is ready.
            _quote(task["draft"] or "")
            if state == "aside" and task["own"]:
                _say(f"    You wrote here on {_when(task['own']['sent'] / 1000, by)}, after the "
                     "question:")
                _quote(task["own"]["text"])
    if state == "open" and aside:
        _say()
        _say(f"Set aside in the last two days: {_reasons_of(aside)}. "
             f"`jobos server tasks {args.job} --state aside` lists them.")
    if state == "aside" and found:
        _say()
        _say(f"`jobos server task {args.job} ID --mine` opens one of them again.")
        if any(task["own"] for task in found):
            _say_whose(by)
    return 0


def _grouped(found: list[dict], state: str, today: str) -> list[tuple[str, list[dict]]]:
    """The tasks of a list under the headings that have any: `[(heading, tasks), ...]`.

    What is set aside stands under its reasons, and everything else under whose it is, the
    person's first. Where no task is with an agent and none has a reply, nobody else works on
    the list. The new ones are the person's as well then, and stand before the rest.

    The records give the newest first, and so does each heading but the person's own. There the
    order is by the day by which a task is due, and of one day by who has waited longest. Somebody
    waits for the answer to a task that has no day, so it counts as due today: what is overdue
    stands before it, and what has time after it.
    """
    if state == "aside":
        groups = [(says, [task for task in found if task["why"] == why])
                  for why, (says, _, _) in _reasons(task["why"] for task in found).items()]
    else:
        groups = [(says, [task for task in found if task["state"] in states])
                  for says, states in HEADINGS]
        groups[0][1].sort(key=lambda task: (task["by"] or today, task["filed"], task["id"]))
        if not any(task["state"] in ("ready", "working") for task in found):
            groups.sort(key=lambda group: group[0] != "New")
    return [group for group in groups if group[1]]


def _reasons(words: Iterable[str]) -> dict[str, tuple[str, str, str]]:
    """`REASONS`, and behind them those of `words` that this command does not know. Of such a
    one it says the word."""
    return {**REASONS, **{word: (word,) * 3 for word in words if word not in REASONS}}


def _reasons_of(aside: dict[str, int]) -> str:
    """How many tasks are set aside for each reason, within one sentence."""
    return ", ".join(f"{aside[why]} {one if aside[why] == 1 else more}"
                     for why, (_, one, more) in _reasons(aside).items() if why in aside)


def _task(args: argparse.Namespace) -> int:
    if args.mine or args.chat:
        return _change(args)
    with _records(args.job) as store:
        by = clock.of(store, args.job)
        task = store.tasks.task(args.job, args.task)
    if args.json:
        print(json.dumps(task, indent=2))
        return 0
    _say(_summary(task))
    gone = {"aside": "set aside", "closed": "closed"}.get(task["state"])
    if gone:
        _say(f"It is {gone}: {WHY.get(task['why'], task['why'])}. "
             f"`jobos server task {args.job} {task['id']} --mine` opens it again.")
    _say()
    _say("The message:")
    if task["asked"] is None:
        _say("  It is no longer in the records.")
    else:
        _message(task["asked"], by)
    for said, heading, none in (
            (task["earlier"], "Before it:", "Nothing is stored of what was said before it."),
            (task["later"], "After it:", "Nothing was said after it.")):
        _say()
        _say(heading if said else none)
        for message in said:
            _message(message, by)
    if task["parts"]:
        _say()
        _say("Also part of this task:")
        for part in task["parts"]:
            _say(_summary(part))
        _say(f"`jobos server task {args.job} ID --mine` makes one of them a task of its own.")
    _say()
    if task["part_of"] is not None:
        _say(f"This is part of task {task['part_of']} and goes where that one goes. "
             f"`jobos server task {args.job} {task['id']} --mine` makes it a task of its own.")
    needs = [] if gone else [f"{says}: {_line(text)}" for says, text in (
        ("Something is missing", task["missing"]), (f"To do{_due(task)}", task["to_do"])) if text]
    for line in needs:
        _say(line)
    if task["drafts"]:
        _say("Drafts:")
    elif not needs and task["part_of"] is None:
        _say("It has no draft yet.")
    for draft in task["drafts"]:
        _say(f"  {_when(draft['created'], by)}  "
             f"{_became(draft, draft is task['drafts'][-1], by)}")
        _quote(draft["text"])
    _say_whose(by)
    return 0


def _change(args: argparse.Namespace) -> int:
    """Make a task the person's, or keep the person's word on its chat."""
    with _records(args.job) as store:
        if args.mine:
            task = store.tasks.mine(args.job, args.task, "command")
            said = f"Task {task['id']} is yours."
        else:
            task = store.tasks.follow(args.job, args.task, args.chat, "command")
            title = _line(task["title"]) or f"of task {task['id']}"
            said = f"In the chat {title} {_CHAT[args.chat]}"
    _say(json.dumps(task, indent=2) if args.json else said)
    return 0


def _dismiss(args: argparse.Namespace) -> int:
    with _records(args.job) as store:
        # Closing a closed task changes nothing and answers what it is, which does not say
        # whether this request closed it. So the task is looked at first.
        was = store.tasks.task(args.job, args.task)["state"]
        task = store.tasks.close(args.job, args.task, "dismissed", args.note, "command")
    if args.json:
        print(json.dumps(task, indent=2))
    elif was == "closed":
        _say(f"Task {task['id']} of {args.job} is closed already: "
             f"{WHY.get(task['why'], task['why'])}.")
    else:
        _say(f"Dismissed this task of {args.job}:")
        _say(_summary(task))
    return 0


def _reader(args: argparse.Namespace) -> int:
    with _records(args.job) as store:
        by = clock.of(store, args.job)
        readers = store.tasks.reader(args.job)
        events = store.tasks.events(args.job, EVENTS)
        counted = store.tasks.counted(args.job, time.time() - DAY)
        names = {client.id: client.name for client in store.clients()}
    if args.json:
        print(json.dumps({"readers": readers, "counted": counted, "events": events}, indent=2))
        return 0
    if not readers:
        _say(f"No reader has delivered anything for {args.job} yet.")
        return 0

    def name(row: dict) -> str:
        # A computer goes by its name, and by its identifier where it is no longer known.
        return _line(names.get(row["client"], row["client"]))

    for reader in sorted(readers, key=lambda reader: (name(reader), reader["source"])):
        _say(f"{name(reader):24} {reader['source']:8} {_health(reader, by)}")
    _say()
    _say_counted(counted)
    if events:
        _say()
    for event in events:
        title = _line(event["title"])
        _say(f"{_when(event['at'], by)}  {name(event):24} "
             f"{_EVENTS.get(event['kind'], event['kind'])}{'  ' + title if title else ''}")
    _say_whose(by)
    return 0


def _health(reader: dict, by: clock.Clock) -> str:
    """What the line of a reader says after its computer and its application: when its last
    delivery came, when its last good one, and what the last one said where it was none."""
    good = ("no good one yet" if reader["good"] is None else
            f"last good one {_when(reader['good'], by)}")
    said = f"last delivery {_when(reader['last'], by)}, {good}"
    if not reader["error"]:
        return said
    why = ": ".join(filter(None, (_line(reader["error"]), _line(reader["detail"]))))
    if reader["error"] in tasks.NO_FAULT:
        return (f"{said}; the last one read nothing, {why} ({reader['busy']} such in a row, "
                "which is nobody's fault)")
    return f"{said}; the last one failed, {why} ({reader['failed']} failed in a row)"


def _say_counted(counted: dict) -> None:
    """Say in numbers how the chats were read in the last day: whether the person's own messages,
    the mentions, the deleted messages and the kinds of the chats are found, and how soon."""
    def many(number: int, one: str, more: str) -> str:
        return f"{number} {one if number == 1 else more}"

    kinds = counted["kinds"]
    _say(f"Read in 24 hours: {many(counted['messages'], 'message', 'messages')}, "
         f"{counted['own']} of them yours. {many(counted['mentions'], 'mentions', 'mention')} "
         f"somebody, {counted['named']} of them you. {counted['gone']} deleted."
         + (f" {counted['wordless']} showed no words, such as a GIF or the card of an app: look "
            "into the chat." if counted["wordless"] else ""))
    _say(f"Chats: {kinds['two']} of two people, {many(kinds['group'], 'group', 'groups')}, "
         f"{kinds['meeting']} of meetings, {kinds['']} not known.")
    if counted["read_after"]:
        half, most = map(round, counted["read_after"])
        _say(f"From the sending to the reading: half within {many(half, 'second', 'seconds')}, "
             f"nine of ten within {most}.")


def _lines(found: list[dict]) -> dict[int, str]:
    """The lines of tasks that stand below each other, by their numbers, in columns: the number,
    the state, who asked or whom the person waits for, the title of the conversation, what is
    asked, and what there is to do. A column that is empty in all of them is left out."""
    rows = [(task["state"], _line(task["who"] == "other" and task["whom"] or task["author"]),
             _line(task["title"]), _asked(task["what"] or task["text"]), _stands(task))
            for task in found]
    wide = [min(max(map(len, column)), WIDEST) for column in zip(*rows)]
    return {task["id"]: f"{task['id']:>4}  " + "  ".join(
        f"{part:{width}}" for part, width in zip(row, wide) if width).rstrip()
        for task, row in zip(found, rows)}


def _asked(text: str) -> str:
    """The first characters of what is asked, on one line."""
    words = _line(text)
    return (words[:FIRST] + "..." if len(words) > FIRST else words) or "(no words)"


def _stands(task: dict) -> str:
    """What there is to do with a task, or why it is closed, where its heading does not say it."""
    if task["state"] == "closed":
        return WHY.get(task["why"], task["why"])
    if task["state"] == "ready":
        return "a reply is ready"
    if task["state"] == "aside":
        return ""
    if task["missing"]:
        return "something is missing"
    return f"to do{_due(task)}" if task["to_do"] else ""


def _due(task: dict) -> str:
    return f" by {task['by']}" if task["by"] else ""


def _summary(task: dict) -> str:
    """The line of a task that stands alone: its number, its state, who asked, the title of the
    conversation where it has one, and the first words of the message."""
    said = (_line(task["author"]), _line(task["title"]), _asked(task["text"]))
    return f"{task['id']:>4}  {task['state']:7}  " + "  ".join(filter(None, said))


def _message(message: dict, by: clock.Clock) -> None:
    """Print one message of a conversation: when it was sent, by whom, and under that its
    words, what it quotes, the names of its files and how many pictures it has."""
    author = _line(message["author"])
    # Each of the two begins with words of its own, so that no name passes for the other.
    whose = f"your own, as {author}" if message["own"] else f"from {author}"
    _say(f"  {_when(message['sent'] / 1000, by)}  {whose}")
    if message.get("gone"):
        _say("    deleted by its author")
    _quote(message["text"])
    if message["quote"]:
        _say("    it quotes:")
        _quote(message["quote"])
    if message["files"]:
        _say("    files:")
        for name in message["files"]:
            _say(QUOTED + _line(name))
    if message["images"]:
        _say(f"    pictures: {message['images']}")


def _became(draft: dict, newest: bool, by: clock.Clock) -> str:
    """What became of a draft, in words. `newest` says whether it is the task's last."""
    if draft["state"] == "ready":
        return "waits for you to send it"
    if draft["sent"] is not None:
        how = draft["sent"]["how"]
        if how == "words":
            return (f"sent with changes ({draft['sent']['share']:.0%} of its words are in the "
                    "message)")
        return _SENT.get(how, f"sent ({how})")
    # A draft stops waiting when a newer one takes its place or when its task is closed.
    how = "set aside when the task was closed" if newest else "replaced by a newer draft"
    return f"{how}, {_when(draft['replaced'], by)}"


def _quote(text: str) -> None:
    """Print the lines of a text that somebody else wrote, each `QUOTED` deep. A line ends
    wherever a line break of any kind stands in the text."""
    for line in text.splitlines():
        _say((QUOTED + _escaped(line)).rstrip())


def _line(text: str) -> str:
    """A text that somebody else wrote, as it stands within one line: every run of white
    space, line breaks among it, is one space."""
    return _escaped(" ".join(text.split()))


def _escaped(text: str) -> str:
    """A text with every control character but the tab written out as an escape."""
    return "".join(sign if sign == "\t" or unicodedata.category(sign) != "Cc"
                   else sign.encode("unicode_escape").decode("ascii") for sign in text)


def _say(line: str = "") -> None:
    """Print a line. A character that the terminal's encoding does not have is written out
    as an escape: a chat holds characters that an older encoding lacks, and printing must
    not fail on them."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    print(line.encode(encoding, "backslashreplace").decode(encoding))


def _when(seconds: float, by: clock.Clock) -> str:
    return by.written(seconds, "%Y-%m-%d %H:%M")


def _say_whose(by: clock.Clock) -> None:
    """Print whose clock the times are by, where the job has a time zone. It is the last line of
    what a command prints of times."""
    if said := by.said():
        _say(said)
