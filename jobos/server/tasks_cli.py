"""`jobos server tasks`, `task`, `dismiss` and `reader`: what awaits the person of a job's
chats, and how the reading of those chats goes, read from the server's records.

Like the other managing commands they work on the records directly and do not need the
server to be running. A reader on a work computer delivers the messages, the job's agent
stores the drafts through the owner's addresses, and these commands show both and close
what needs no reply. `jobos.server.tasks` has the rules.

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
import unicodedata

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

# What awaits the person comes first, then what an agent has, then what waits for one.
_ORDER = ("ready", "working", "new", "closed")

_CLOSED = {"sent": "its draft was sent", "answered": "it was answered without its draft",
           "no_reply": "there was nothing to send", "dismissed": "it was dismissed"}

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
        "tasks", help="list the messages of a job's chats that await a reply, each with "
                      "the draft that is ready to be sent")
    listing.add_argument("job")
    listing.add_argument("--state", choices=("open", *tasks.STATES),
                         help="only the tasks of this state (default: open, which is all "
                              "that are not closed)")
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(run=guarded(_refused(_tasks)))

    one = actions.add_parser("task", help="show a task: its message, what was said before "
                                          "and after it, and its drafts")
    one.add_argument("job")
    one.add_argument("task", metavar="ID", help="its number, as `jobos server tasks` shows it")
    one.add_argument("--json", action="store_true")
    one.set_defaults(run=guarded(_refused(_task)))

    dismiss = actions.add_parser("dismiss", help="close a task that needs no reply")
    dismiss.add_argument("job")
    dismiss.add_argument("task", metavar="ID",
                         help="its number, as `jobos server tasks` shows it")
    dismiss.add_argument("--note", metavar="TEXT", default="",
                         help="a sentence to keep with the task")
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
        found = store.tasks.tasks(args.job, state)
    # The records give the newest first, and the sort keeps that order within each state.
    found.sort(key=lambda task: _ORDER.index(task["state"]))
    if args.json:
        print(json.dumps(found, indent=2))
        return 0
    if not found:
        _say(f"No task of {args.job} is {state}.")
    for task in found:
        _say(_summary(task))
        # A task has the words of a draft exactly while it is ready.
        _quote(task["draft"] or "")
    return 0


def _task(args: argparse.Namespace) -> int:
    with _records(args.job) as store:
        by = clock.of(store, args.job)
        task = store.tasks.task(args.job, args.task)
    if args.json:
        print(json.dumps(task, indent=2))
        return 0
    _say(_summary(task))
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
    _say()
    _say("Drafts:" if task["drafts"] else "It has no draft yet.")
    for draft in task["drafts"]:
        _say(f"  {_when(draft['created'], by)}  "
             f"{_became(draft, draft is task['drafts'][-1], by)}")
        _quote(draft["text"])
    _say_whose(by)
    return 0


def _dismiss(args: argparse.Namespace) -> int:
    with _records(args.job) as store:
        # Closing a closed task changes nothing and answers what it is, which does not say
        # whether this request closed it. So the task is looked at first.
        task = store.tasks.task(args.job, args.task)
        if task["state"] != "closed":
            task = store.tasks.close(args.job, args.task, "dismissed", args.note, "command")
            _say(f"Dismissed this task of {args.job}:")
            _say(_summary(task))
            return 0
    _say(f"Task {task['id']} of {args.job} is closed already: "
         f"{_CLOSED.get(task['why'], task['why'])}.")
    return 0


def _reader(args: argparse.Namespace) -> int:
    with _records(args.job) as store:
        by = clock.of(store, args.job)
        readers = store.tasks.reader(args.job)
        events = store.tasks.events(args.job, EVENTS)
        names = {client.id: client.name for client in store.clients()}
    if args.json:
        print(json.dumps({"readers": readers, "events": events}, indent=2))
        return 0
    if not readers:
        _say(f"No reader has delivered anything for {args.job} yet.")
        return 0

    def name(row: dict) -> str:
        # A computer goes by its name, and by its identifier where it is no longer known.
        return _line(names.get(row["client"], row["client"]))

    for reader in sorted(readers, key=lambda reader: (name(reader), reader["source"])):
        _say(f"{name(reader):24} {reader['source']:8} {_health(reader, by)}")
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


def _summary(task: dict) -> str:
    """The line of a task: its number, its state, who asked, the title of the conversation
    where it has one, and the first words of the message."""
    words = _line(task["text"])
    if len(words) > FIRST:
        words = words[:FIRST] + "..."
    said = (_line(task["author"]), _line(task["title"]), words or "(no words)")
    return f"{task['id']:>4}  {task['state']:7}  " + "  ".join(filter(None, said))


def _message(message: dict, by: clock.Clock) -> None:
    """Print one message of a conversation: when it was sent, by whom, and under that its
    words, what it quotes, the names of its files and how many pictures it has."""
    author = _line(message["author"])
    # Each of the two begins with words of its own, so that no name passes for the other.
    whose = f"your own, as {author}" if message["own"] else f"from {author}"
    _say(f"  {_when(message['sent'] / 1000, by)}  {whose}")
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
