"""`jobos server tasks`, `task`, `dismiss` and `reader`: whose each message of a job's chats is,
what was set aside and why, the reply that an agent wrote with what it rests on, and how the
reading of those chats goes, read from the server's records.

Like the other managing commands they work on the records directly and do not need the
server to be running. A reader on a work computer delivers the messages, the job's agent
stores the drafts through the owner's addresses, and these commands show both, close what
needs no reply and bring back what was set aside. `jobos.server.tasks` and
`jobos.server.drafts` have the rules. The list says that a reply is ready and no more, as the
page does: whoever takes one has it before them with what it rests on.

What the person promised in a meeting stands on the same list (`jobos.server.promises`). In the
place of a message it has the words of its statement, and where they come from.

Where an agent looks at the chats by itself (`jobos.server.looks`), they also say why a task has no
reply yet, and take a request for one. As long as no agent of the job has asked for such work they
say nothing of it.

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
from jobos.server import chores, clock, drafts, promises, run, tasks, which_job
from jobos.server.looks import NEVER, sentence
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
       "short": "it is only a word or two", "no_promise": "it is no promise of yours any more"}
"""Why a task is set aside or closed, said of that task."""

PROMISED = "you promised it"
"""What stands in the place of whoever asks where nobody does, and with it at a message about the
same thing."""

NOT_READ = ("Promises in meetings are not on this list. `jobos server job set {} --read-meetings on` "
            "has the daily pass find them.")
"""What stands under a list that can have no such promise, because no agent looks for them."""

UNREAD = "not checked by you"
"""What is said of a promise that an agent has noted and that the person has not accepted yet."""

WANTED = "You asked for a reply."
"""What stands at such a task before the reason why it has none, and alone in its line of the list
where that reason stands under the list."""

_CHAT = {"all": "every message is yours.", "named": "only messages that name you are yours.",
         "none": "no message becomes a task."}

_SIDES = {"me": "you", "them": "the others"}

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
                      "are, and to which of them a reply is ready")
    which_job.may_be_left_out(listing)
    listing.add_argument("--state", choices=("open", *tasks.STATES),
                         help="only the tasks of this state (default: open, which is all "
                              "that are neither set aside nor closed)")
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(run=guarded(_refused(_tasks)))

    one = actions.add_parser(
        "task", help="show a task: its message, what was said before and after it, and the reply "
                     "that your agent wrote with what it rests on; or change whose it is")
    one.add_argument("job")
    one.add_argument("task", metavar="ID", help="its number, as `jobos server tasks` shows it")
    change = one.add_mutually_exclusive_group()
    change.add_argument("--mine", action="store_true",
                        help="make the task yours, also one that was set aside or closed")
    change.add_argument("--wait", metavar="WHOM",
                        help="wait for somebody, whom you name as the chats do: the task is yours "
                             "again when they write, in any chat that is read")
    change.add_argument("--done", action="store_true", help="close the task, because it is done")
    change.add_argument("--same", metavar="ID", type=int,
                        help="make it one line with another open task that is the same thing: a "
                             "message with what you promised, or two messages")
    change.add_argument("--not-same", action="store_true",
                        help="part it again from the tasks with which it is one line")
    change.add_argument("--wrong", action="store_true",
                        help="note that the reply that your agent wrote says something wrong. "
                             "Nothing else changes with it")
    change.add_argument("--chat", choices=tasks.FOLLOWS,
                        help="which messages of its chat are for you from then on: all of them, "
                             "only those that name you, or none")
    # They say something only to somebody whose agent looks at the chats by itself, and the help
    # does not know of which job it is read. So the print of a task names them where they hold.
    change.add_argument("--draft", action="store_true", help=argparse.SUPPRESS)
    change.add_argument("--back", metavar="WORD", help=argparse.SUPPRESS)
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
    which_job.may_be_left_out(reader)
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
        store.looks.over(job)       # no task is said to be with an agent whose time is up
        yield store
    finally:
        store.close()


def _tasks(args: argparse.Namespace) -> int:
    state = args.state or "open"
    with _records(args.job) as store:
        by = clock.of(store, args.job)
        found = store.tasks.tasks(args.job, state)
        aside = store.tasks.aside(args.job)
        now = time.time()
        looks = store.looks.today(args.job, now)
        asks = None if looks["asked_at"] is None else store.looks.asks(args.job, now)
        unsent = store.looks.not_sent(args.job)
        reads = store.job_settings.all(args.job)["read_meetings"]
        if asks is not None:
            stands = store.looks.standings(args.job, now)
            found = [{**task, "standing": stands.get(task["id"])} for task in found]
    groups = _grouped(found, state, str(by.date(now)), asks)
    if args.json:
        print(json.dumps([task for _, tasks in groups for task in tasks], indent=2))
        return 0
    if not found:
        _say(f"No task of {args.job} is {'set aside' if state == 'aside' else state}.")
    lines = _lines(found, by)
    for heading, under in groups:
        _say(heading)
        for task in under:
            _say(lines[task["id"]])
            if state == "aside" and task["own"]:
                _say(f"    You wrote here on {_when(task['own']['sent'] / 1000, by)}, after the "
                     "question:")
                _quote(task["own"]["text"])
    if any(task["state"] == "ready" for task in found):
        _say()
        _say(f"`jobos server task {args.job} ID` shows a reply with what it rests on.")
    if state == "open" and aside:
        _say()
        _say(f"Set aside in the last two days: {_reasons_of(aside)}. "
             f"`jobos server tasks {args.job} --state aside` lists them.")
    if state == "open" and asks is not None:
        _say()
        _say(_used(looks) if asks else _stopped(looks, by))
        if unsent:
            *others, last = map(str, unsent)
            _say(f"The message{'s about the tasks' if others else ' about task'} "
                 f"{', '.join(others) + ' and ' if others else ''}{last} could not be sent. "
                 "The command hermes send --list shows the places.")
    if state == "open" and not reads and not any(task.get("promised") for task in found):
        _say()
        _say(NOT_READ.format(args.job))
    if state == "aside" and found:
        _say()
        _say(f"`jobos server task {args.job} ID --mine` opens one of them again.")
        if any(task["own"] for task in found):
            _say_whose(by)
    if any(map(promises.is_one, found)) and by.said():
        _say()
        _say_whose(by)
    return 0


def _grouped(found: list[dict], state: str, today: str,
             asks: bool | None) -> list[tuple[str, list[dict]]]:
    """The tasks of a list under the headings that have any: `[(heading, tasks), ...]`.

    What is set aside stands under its reasons, and everything else under whose it is, the
    person's first. `asks` is whether an agent asks for work. Where none does, nobody else looks
    at the new ones by itself: they are the person's as well, and stand before the rest. Where none
    ever has (None), an agent works on the list if a task is with it or has a reply.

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
        works = asks if asks is not None else any(
            task["state"] in ("ready", "working") for task in found)
        if not works:
            groups.sort(key=lambda group: group[0] != "New")
    return [group for group in groups if group[1]]


def _used(looks: dict) -> str:
    """How many looks of the day an agent has used, in the words of the page."""
    used, most = looks["used"], looks["most"]
    if not most:
        return NEVER
    if used > most:
        return f"{used} looks of today are used, more than the {most} that are set for a day."
    if most == 1:
        return f"The one look of today is {'used' if used else 'not used yet'}."
    return f"{used} of the {most} looks of today {'is' if used == 1 else 'are'} used."


def _stopped(looks: dict, by: clock.Clock) -> str:
    """That no agent asks for work any more, and since when. A person can ask for a reply before one
    ever did."""
    at = looks["asked_at"]
    return sentence("nobody", since="" if at is None else _when(at, by))


def _reasons(words: Iterable[str]) -> dict[str, tuple[str, str, str]]:
    """`REASONS`, and behind them those of `words` that this command does not know. Of such a
    one it says the word."""
    return {**REASONS, **{word: (word,) * 3 for word in words if word not in REASONS}}


def _reasons_of(aside: dict[str, int]) -> str:
    """How many tasks are set aside for each reason, within one sentence."""
    return ", ".join(f"{aside[why]} {one if aside[why] == 1 else more}"
                     for why, (_, one, more) in _reasons(aside).items() if why in aside)


def _task(args: argparse.Namespace) -> int:
    from jobos.server import workstreams_cli      # which prints as this module does

    if (args.mine or args.chat or args.wait is not None or args.done or args.wrong or args.draft
            or args.back is not None or args.same is not None or args.not_same):
        return _change(args)
    with _records(args.job) as store:
        by, now = clock.of(store, args.job), time.time()
        task = store.tasks.task(args.job, args.task)
        looks = store.looks.today(args.job, now)
        if looks["asked_at"] is not None:
            task["standing"] = store.looks.standing(args.job, task["id"], now)
        pilot = store.autopilot.at(args.job, task)
        if pilot:
            task["autopilot"] = pilot
        if place := store.workstreams.shown(args.job, task["id"]):
            task["workstream"] = place
    if args.json:
        print(json.dumps(task, indent=2))
        return 0
    _say(_summary(task))
    workstreams_cli.say_place(place)
    gone = {"aside": "set aside", "closed": "closed"}.get(task["state"])
    if gone:
        again = f" `jobos server task {args.job} {task['id']} --mine` opens it again."
        _say(f"It is {gone}: {WHY.get(task['why'], task['why'])}."
             f"{'' if task['why'] == promises.NO_PROMISE else again}")
    _say()
    promised = promises.is_one(task)
    if promised:
        _promise(args.job, task, by)
    elif chores.is_one(task):
        _say(f"{_line(task['author'])}, noted {_when(task['asked']['sent'] / 1000, by)}:")
        _quote(task["asked"]["text"])
    else:
        _conversation(task, by)
    if task["parts"]:
        _say()
        _say("Also part of this task:")
        for part in task["parts"]:
            _say(_summary(part))
        _say(f"`jobos server task {args.job} ID --mine` makes one of them a task of its own.")
    if task["part_of"] is not None:
        _say()
        _say(f"This is part of task {task['part_of']} and goes where that one goes. "
             f"`jobos server task {args.job} {task['id']} --mine` makes it a task of its own.")
    _say_drafts(task, by)
    if pilot:
        from jobos.server import autopilot_cli      # which prints as this module does
        autopilot_cli.say_task(args.job, task["id"], pilot, by)
    if looks["asked_at"] is not None and task["part_of"] is None and not promised:
        _say_looks(task, _stopped(looks, by), f"`jobos server task {args.job} {task['id']}")
    _say_whose(by)
    return 0


def _conversation(task: dict, by: clock.Clock) -> None:
    """Print the message of a task, and what was said before and after it."""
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


def _promise(job: str, task: dict, by: clock.Clock) -> None:
    """Print what the person promised, where, and in which words, and how it goes off the list."""
    said, its = task["promised"], f"`jobos server statement {{}} {job} {task['message']}"
    if said is None:
        _say("The statement is no longer in the memory.")
        return
    stands = task["why"] != promises.NO_PROMISE
    _say(f"{'You promised it' if stands else 'It was noted as a promise of yours'}, "
         f"{_where(said, by)}:")
    _quote(said["text"])
    if said["quote"]:
        _say("    in the words:")
        _quote(said["quote"])
    if not stands:
        _say(f"{its.format('show')}` says what has become of it.")
        return
    if said["standing"] == "unread":
        _say(f"Noted by your agent, {UNREAD}. {its.format('accept')}` accepts it.")
    if task["state"] != "closed":
        _say(f"`jobos server task {job} {task['id']} --done` takes it off the list. "
             "The memory keeps it.")
    _say(f"{its.format('correct')} --whose NAME` says whose it is, where it is not yours.")


def _where(said: dict, by: clock.Clock) -> str:
    """Where a promise comes from, on one line."""
    return _line(promises.where(said, lambda moment: _when(moment, by)))


def _say_looks(task: dict, stopped: str, command: str) -> None:
    """Print why a task has no reply yet and how to ask for one, or what the person said of the
    reply that awaits them and how to send it back. Only somebody whose agent looks at the chats by
    itself reads that. `stopped` says since when no agent asks for work."""
    ready = [draft for draft in task["drafts"]
             if draft["state"] == "ready" and draft["gone"] is None]
    stands, back = task["standing"] or {}, ready[0]["back"] if ready else None
    why = stopped if stands.get("word") == "nobody" else stands.get("sentence", "")
    if ready:
        if back or why:
            said = (f"You sent it back: \"{_line(back['word'])}\"." if back else
                    "You asked for another reply.")
            _say(f"{said} {why}".rstrip())
        _say(f"{command} --back \"shorter\"` sends it back, with a word on what should be "
             "different.")
        return
    if task["drafts"]:
        _say()
    if why:
        _say(f"{WANTED} {why}" if stands.get("asked") and stands["word"] != "asked" else why)
    elif task["state"] == "working":
        _say("It is with your agent.")
    if task["state"] in ("new", "yours", "ready") and not stands.get("asked"):
        _say(f"{command} --draft` asks for a reply.")


def _say_drafts(task: dict, by: clock.Clock) -> None:
    """Print what is said of a task beside its message, each part under an empty line: what is
    missing or to be done, the drafts that await nobody, and last the reply that awaits the
    person, with what it rests on. A draft whose words were taken out awaits nobody."""
    needs = _needs(task)
    ready = [draft for draft in task["drafts"]
             if draft["state"] == "ready" and draft["gone"] is None]
    if needs:
        _say()
        for line in needs:
            _say(line)
        if task["rests_on"]:
            _say("This rests on:")
            _rests(task["rests_on"], by)
    if task["lost"] is not None:
        _say()
        took = "what your agent said of it" if promises.is_one(task) else "its reply"
        _say(f"A deletion took {took}, {_when(task['lost'], by)}, with what it rested on.")
    if len(task["drafts"]) > len(ready):
        _say()
        _say("Drafts:")
    for draft in task["drafts"]:
        if draft not in ready:
            label = f"{_line(draft['label'])}: " if draft["label"] else ""
            _say(f"  {_when(draft['created'], by)}  {label}{_became(draft, task, by)}")
            _words(draft, by)
    if ready:
        _say()
        _reply(task, ready, by)
    elif not needs and not task["drafts"] and task["part_of"] is None \
            and not chores.no_reply(task):
        _say()
        _say("It has no draft yet.")


def _needs(task: dict) -> list[str]:
    """What is said of a task beside its replies, in the words of the page: what is missing for
    one, what there is to do, and for whom the person waits, or will wait once the reply is sent.
    Of a task that is off the list only its note counts, such as why it needed no reply."""
    whom = {"waiting": "You wait for ", "ready": "Once you have sent your reply, you wait for "}
    if task["state"] in ("aside", "closed"):
        said = [("Note: ", task["note"], "")]
    else:
        said = [("Something is missing: ", task["missing"], ""),
                (f"To do{_due(task)}: ", task["to_do"], ""),
                (whom.get(task["state"]), task["whom"], ".")]
    return [f"{before}{_line(text)}{after}" for before, text, after in said if before and text]


def _reply(task: dict, ready: list[dict], by: clock.Clock) -> None:
    """Print the replies that await the person, which were written together, and what they rest on.
    Above them stands how many messages came since, because those can make them old."""
    from jobos.server import workstreams_cli      # which prints as this module does

    [first, *others] = ready
    came = sum(not said["own"] and not said.get("gone")
               and (said["id"] > first["read"] if first.get("read") else
                    said["sent"] / 1000 > first["created"]) for said in task["later"])
    written = f"written {_when(first['created'], by)} by your agent"
    if came:
        _say(f"{came} {'message' if came == 1 else 'messages'} came after this reply was written.")
    _say(f"{len(ready)} replies to choose from, {written}. You send one of them." if others else
         f"Your reply, {written}, is yours to send:")
    for draft in ready:
        if draft["label"]:
            _say(f"Your reply: {_line(draft['label'])}")
        _words(draft, by)
        if draft["loose"]:
            words = ", ".join(f'"{_line(word)}"' for word in draft["loose"])
            _say(f"    in none of its sources: {words}")
    workstreams_cli.say_knows(task.get("workstream"))
    if not first["rests_on"]:
        _say("It rests on nothing that is recorded.")
    else:
        _say("They rest on:" if others else "It rests on:")
        _rests(first["rests_on"], by)


def _words(draft: dict, by: clock.Clock) -> None:
    """Print the words of a draft, and that the person called it wrong."""
    _quote(draft["text"])
    if draft["gone"] is not None:
        _say(f"    its words were taken out, {_when(draft['gone'], by)}")
    if draft["wrong"]:
        _say("    you said that it was wrong")


def _rests(things: list[dict], by: clock.Clock) -> None:
    """Print the things on which something rests, each with its number, its place and its words."""
    for thing in things:
        _say(f"  {thing['number']}  {_place(thing, by)}:")
        if thing.get("gone"):
            _say("    deleted by its author")
        _quote(thing["quote"])


def _place(thing: dict, by: clock.Clock) -> str:
    """Where a thing stands, in the words of the page. What was said or shown has its second, as
    the transcript of a meeting and the words on a screen are printed with it."""
    kind, at, side = thing["kind"], thing["at"], _SIDES.get(thing["side"])
    title = f", {_line(thing['title'])}" if thing["title"] else ""
    if kind == "meeting":
        return f"in a meeting, {by.written(at)}, {side}"
    if kind == "statement":
        return (f"in a statement from the meeting, {by.written(at)}, {side}" if side else
                "in a statement of the memory")
    if kind == "screen":
        return f"on your screen, {by.written(at)}{title}"
    if kind == "chat":
        return f"in this chat, {_when(at, by)}"
    record = "in a note" if at is None else (
        f"in the record of the meeting, {_when(at, by)}" if thing["client"] else
        f"in the record of {by.date(at)}")
    return record + (", which is gone" if thing["title"] is None else title)


def _change(args: argparse.Namespace) -> int:
    """Change a task by the person's word: whose it is, what counts in its chat, or what they say
    of its reply."""
    with _records(args.job) as store:
        if args.mine:
            task = store.tasks.mine(args.job, args.task, "command")
            said = f"Task {task['id']} is yours."
        elif args.wait is not None:
            task = drafts.wait(store, args.job, args.task, args.wait, time.time(), "command")
            said = f"Task {task['id']} waits for {_line(task['whom'])}."
        elif args.same is not None:
            task = store.tasks.same(args.job, args.task, args.same, "command")
            said = (f"Tasks {int(args.task)} and {args.same} are one line now, that of task "
                    f"{task['id']}.")
        elif args.not_same:
            task = store.tasks.same(args.job, args.task, None, "command")
            said = f"Task {task['id']} is one line with no other task."
        elif args.wrong:
            task = drafts.wrong(store, args.job, args.task, time.time(), "command")
            said = f"Noted: the reply to task {task['id']} was wrong."
        elif args.draft or args.back is not None:
            task, said = _asked_for(store, args)
        elif args.done:
            task, before = _closed(store, args, "done")
            said = before or f"Task {task['id']} is done."
        else:
            task = store.tasks.follow(args.job, args.task, args.chat, "command")
            title = _line(task["title"]) or f"of task {task['id']}"
            said = f"In the chat {title} {_CHAT[args.chat]}"
    _say(json.dumps(task, indent=2) if args.json else said)
    return 0


def _asked_for(store: Store, args: argparse.Namespace) -> tuple[dict, str]:
    """Ask for a reply to a task, or send its last one back with a word. -> the task, and what is
    said of it: where no agent asks for work the records keep that until one does."""
    if args.back is not None and not _line(args.back):
        raise ValueError("--back takes a word on what should be different")
    now, by = time.time(), clock.of(store, args.job)
    task = drafts.ask(store, args.job, args.task, args.back, now, "command")
    if task["state"] == "working":
        return task, f"Task {task['id']} is with your agent{' again' if args.back else ''}."
    stopped = _stopped(store.looks.today(args.job, now), by)
    return task, f"{stopped} Task {task['id']} is looked at first once one does."


def _closed(store: Store, args: argparse.Namespace, why: str, note: str = "") -> tuple[dict, str]:
    """Close a task. -> the task, and the sentence for one that was closed already, or "".

    Closing a closed task changes nothing and answers what it is, which does not say whether this
    request closed it. So the task is looked at first."""
    was = store.tasks.task(args.job, args.task)["state"]
    task = store.tasks.close(args.job, args.task, why, note, "command")
    return task, "" if was != "closed" else (
        f"Task {task['id']} of {args.job} is closed already: {WHY.get(task['why'], task['why'])}.")


def _dismiss(args: argparse.Namespace) -> int:
    with _records(args.job) as store:
        task, before = _closed(store, args, "dismissed", args.note)
    if args.json:
        print(json.dumps(task, indent=2))
    elif before:
        _say(before)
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


def _lines(found: list[dict], by: clock.Clock) -> dict[int, str]:
    """The lines of tasks that stand below each other, by their numbers, in columns: the number,
    the state, who asked or whom the person waits for, the title of the conversation, what is
    asked, and what there is to do. A promise says in the place of the first two that it is one,
    and where it was made. A column that is empty in all of them is left out."""
    def place(task: dict) -> str:
        if promises.is_one(task):
            return _where(task["promised"], by) if task["promised"] else ""
        return _line(task["title"])

    rows = [(task["state"], _line(task["whom"]) if task["who"] == "other" and task["whom"]
             else _by_whom(task), place(task), _asked(task["what"] or task["text"]), _stands(task))
            for task in found]
    wide = [min(max(map(len, column)), WIDEST) for column in zip(*rows)]
    return {task["id"]: f"{task['id']:>4}  " + "  ".join(
        f"{part:{width}}" for part, width in zip(row, wide) if width).rstrip()
        for task, row in zip(found, rows)}


def _asked(text: str) -> str:
    """The first characters of what is asked, on one line."""
    words = _line(text)
    return (words[:FIRST] + "..." if len(words) > FIRST else words) or "(no words)"


def _by_whom(task: dict) -> str:
    """Who asks, or that nobody does."""
    return PROMISED if promises.is_one(task) else _line(task["author"])


def _stands(task: dict) -> str:
    """What there is to do with a task, or why it is closed, where its heading does not say it, and
    what is to be known of a promise."""
    said, one = task.get("promised"), promises.is_one(task)
    if task["state"] == "closed":
        return WHY.get(task["why"], task["why"])
    known = f"{PROMISED} too" if said and not one else \
        UNREAD if said and said["standing"] == "unread" else ""
    return ", ".join(filter(None, (_to_do_with(task), known)))


def _to_do_with(task: dict) -> str:
    if task["state"] == "ready":
        return "a reply is ready"
    if task["state"] == "aside":
        return ""
    stands = task.get("standing")
    if stands and stands["word"] != "nobody":
        return stands["sentence"]
    if stands and stands.get("asked"):      # that no agent asks for work stands under the list
        return WANTED
    if task["missing"]:
        return "something is missing"
    return f"to do{_due(task)}" if task["to_do"] else ""


def _due(task: dict) -> str:
    return f" by {task['by']}" if task["by"] else ""


def _summary(task: dict) -> str:
    """The line of a task that stands alone: its number, its state, who asked, the title of the
    conversation where it has one, and the first words of the message."""
    said = (_by_whom(task), _line(task["title"]), _asked(task["text"]))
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


def _became(draft: dict, task: dict, by: clock.Clock) -> str:
    """What became of a draft of a task, in words. The drafts of one round were written together,
    and the person sends one of them."""
    if draft["state"] == "ready":
        return "waits for you to send it"
    if draft["sent"] is not None:
        how = draft["sent"]["how"]
        if how == "words":
            return (f"sent with changes ({draft['sent']['share']:.0%} of its words are in the "
                    "message)")
        return _SENT.get(how, f"sent ({how})")
    if any(one["sent"] for one in task["drafts"] if one["round"] == draft["round"]):
        return "not taken"
    if draft["back"]:
        return (f"you sent it back {_when(draft['back']['at'], by)}: "
                f"\"{_line(draft['back']['word'])}\"")
    # A draft stops waiting when a newer one takes its place, when its task is closed, or when
    # that goes elsewhere, as it does when the person takes it.
    newest = draft["round"] == task["drafts"][-1]["round"]
    if newest and draft["replaced"] != task["closed"]:
        return f"no longer offered since {_when(draft['replaced'], by)}"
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
