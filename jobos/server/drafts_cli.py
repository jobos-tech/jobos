"""`jobos server drafts`: how good the replies to colleagues were that an agent drafted for a job
(`jobos.server.drafts_numbers`), and how their words are taken out. Here is also what the commands
say of the replies that lose their words (`jobos.server.forgetting`).

What the command prints of the numbers can be handed to somebody else as it is. So it names the job
by its short name and nobody else, and it does not say whose clock the days are by: the time zone of
a job says where the person is.
"""

from __future__ import annotations

import argparse
import json
import re
import textwrap
import time
from datetime import date, timedelta

from jobos import paths
from jobos.server import clock, drafts_numbers, engines, forgetting, run
from jobos.server.store import Store

DAYS = 14
"""How many days the numbers are of where `--days` is left out."""

FEW = 20
"""How many replies there are at the least by which somebody can judge."""

ROOM = 56
"""How many characters the parts of a number have on one line."""


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    drafts = actions.add_parser(
        "drafts", help="show how good the replies were that an agent drafted for a job, or take "
                       "out their words",
        description="Show in numbers how good the replies to your colleagues were that an agent of "
                    "a job drafted: how many you sent as they were, changed, sent back or did not "
                    "use, how long you waited for them, and what they took of the agent's model. "
                    "No word of a chat is in it and nobody's name, so you can hand it to somebody "
                    "else. With --forget the command takes the words of the replies out instead.")
    drafts.add_argument("job")
    which = drafts.add_mutually_exclusive_group()
    which.add_argument("--days", type=int, default=DAYS, metavar="N",
                       help=f"of how many days up to today, from 1 to {forgetting.KEEP_DAYS} "
                            f"(default: {DAYS})")
    which.add_argument(
        "--forget", metavar="NUMBER|all",
        help="take out the words of the replies to the task with this number, or of all replies of "
             "the job, also of one that you have not sent yet, and what was said of the task, or "
             "of all tasks: what is asked, what is missing for an answer and what is to be done, "
             "also a note that you gave one yourself. What they rest on goes with them. The tasks "
             "stay with the messages of your colleagues, and so does how and when a reply was sent")
    drafts.add_argument("--json", action="store_true", help="the numbers for a program")
    drafts.set_defaults(run=guarded(_drafts))


def _drafts(args: argparse.Namespace) -> int:
    if args.forget is None:
        return _numbers(args)
    if args.json:
        raise ValueError("--json is for the numbers, and --forget shows none")
    return _forget(args)


def _numbers(args: argparse.Namespace) -> int:
    if not 1 <= args.days <= forgetting.KEEP_DAYS:
        raise ValueError(f"--days is a whole number from 1 to {forgetting.KEEP_DAYS}")
    dirs = paths.prepare(paths.dirs())
    store = Store(run.store_path(dirs))
    try:
        job = store.job(args.job)["slug"]       # refuses a job that is not there
        by = clock.of(store, job)
        until = by.date(time.time())
        since = until - timedelta(days=args.days - 1)
        numbers = drafts_numbers.counted(store, job, by.day(since)[0], by.day(until)[1], by,
                                         dirs.state)
    finally:
        store.close()
    if args.json:
        print(json.dumps({"from": str(since), "to": str(until), **numbers}, indent=2))
        return 0
    print("\n".join(printed(job, since, until, numbers)))
    return 0


def printed(job: str, since: date, until: date, numbers: dict) -> list[str]:
    """The lines that show what `drafts_numbers.counted` gives of a job from one day to another. A
    line is missing where its number cannot be known. What a number is made of has no part that
    is 0."""
    period = str(since) if since == until else f"{since} to {until}"
    if not any(numbers[of]["all"] for of in ("messages", "looks", "replies")):
        return [f"{job}, {period}", "", "Nobody wrote to you in the chats that JobOS reads, so "
                                        "there is nothing to count."]
    days, rows = numbers["days"], _rows(numbers)
    wide = max(len(name) for name, *_ in rows)
    most = max(len(f"{number:,}") for _, number, _ in rows if number is not None)
    lines = [f"{job}, {period}, {days} day{'' if days == 1 else 's'} with messages", ""]
    for name, number, said in rows:
        # No line ends within a part, whose blanks are none that a line can break at.
        first, *more = textwrap.wrap(said, ROOM) or [""]
        count = "" if number is None else f"{number:,}"
        lines.append(f"{name:{wide}}  {count:>{most}}   {first}".rstrip())
        lines += [" " * (wide + most + 5) + line for line in more]
    if numbers["replies"]["all"] < FEW:
        lines += ["", f"Fewer than {FEW} replies are too few to judge by."]
    return [line.replace(_FIRM, " ") for line in lines]


_FIRM = "\N{NO-BREAK SPACE}"


def _parts(of: dict, names: dict[str, str]) -> str:
    """What a number is made of, each part with its name and none that is 0."""
    return ", ".join(f"{name} {of[key]:,}".replace(" ", _FIRM)
                     for key, name in names.items() if of[key])


def _rows(numbers: dict) -> list[tuple[str, int | None, str]]:
    """What stands in each line: its name, its number or None, and what is said of that."""
    messages, looks, replies = (numbers[of] for of in ("messages", "looks", "replies"))
    needless, wrong = numbers["no_reply"], numbers["wrong"]
    rows = [("Messages", messages["all"],
             f"meant for you {messages['meant']:,}" if messages["all"] else ""),
            ("Looks", looks["all"], _parts(looks, {
                "reply": "a reply", "open": "something missing or to do", "no_reply": "not needed",
                "given_up": "no result", "overtaken": "overtaken", "at_work": "at work"}))]
    if looks["all"]:
        rows.append(("  asked for by you", looks["asked"], ""))
    rows.append(("Replies", replies["all"], _parts(replies, {
        "as_written": "sent as written", "changed": "changed", "sent_back": "sent back",
        "not_used": "not used", "overtaken": "overtaken", "waiting": "not used so far"})))
    if replies["all"]:
        rows.append(("  written in a chat", replies["in_a_chat"], ""))
    if replies["changed"]:
        share = f"{numbers['changed_by']:.0%}"
        rows.append(("  changed", None, f"in {share} of its words" if replies["changed"] == 1 else
                     f"half of them in {share} of their words or less"))
    if replies["sent_back"]:
        rows.append(("  sent back", None, f"sent in a later version {numbers['sent_later']:,}"))
    rows.append(("No reply needed", needless["all"],
                 f"you answered {needless['answered']:,} within an hour and brought back "
                 f"{needless['brought_back']:,}" if needless["all"] else ""))
    for key, name in (("short", "Only a word or two"),
                      ("not_named", "In a group, without your name")):
        of = numbers[key]
        rows.append((name, of["all"],
                     f"you answered {of['answered']:,} within an hour" if of["all"] else ""))
    if loose := numbers["loose"]:
        rows.append(("A word in none of its sources", loose["all"], f"of {loose['of']:,}" + (
            f", and you changed {loose['changed']:,} of them" if loose["all"] else "")))
    rows.append(("Said to be wrong", wrong["all"],
                 f"you sent {wrong['sent']:,} of them" if wrong["all"] else ""))
    if unread := numbers["unread"]:
        rows.append(("Sent before they could be read", unread["all"], f"of {unread['of']:,}"))
    if seconds := numbers["seconds"]:
        rows.append(("From the message to the reply", None,
                     f"half within {_long(seconds['half'])}, nine of ten within "
                     f"{_long(seconds['most'])}"))
    if tokens := numbers["tokens"]:
        rows.append(("Taken by the agent's model", None,
                     f"{'at least ' if tokens['at_least'] else ''}{tokens['a_look']:,} tokens a "
                     "look"))
    return rows


def _long(seconds: int) -> str:
    """How long something took, as `3:10`, and as `1:03:10` from an hour on."""
    minutes, rest = divmod(seconds, 60)
    hours, minutes = divmod(minutes, 60)
    return f"{hours}:{minutes:02}:{rest:02}" if hours else f"{minutes}:{rest:02}"


def _forget(args: argparse.Namespace) -> int:
    if args.forget != "all" and not re.fullmatch("[0-9]{1,18}", args.forget):
        raise ValueError("--forget takes the number of a task, or all")
    store = Store(run.store_path(paths.prepare(paths.dirs())))
    try:
        store.job(args.job)
        gone = forgetting.forget_words(
            store, args.job, None if args.forget == "all" else int(args.forget), time.time(),
            "command")
        unsettled = store.unsettled()
    finally:
        store.close()
    replies, tasks = gone["replies"], gone["tasks"]
    if not replies and not tasks:
        print("There is no reply whose words are left, and nothing that was said of a task.")
        return 0
    if replies:
        print("Forgot the words of 1 reply. Its numbers stay." if replies == 1 else
              f"Forgot the words of {replies} replies. Their numbers stay.")
    if tasks:
        print(f"Forgot what was said of {_tasks(tasks)}. "
              f"The {'task stays' if len(tasks) == 1 else 'tasks stay'}.")
    if unsettled:
        print("The words can still be read in the files of the records, because another program "
              "had them open. JobOS tries again at the next deletion and when the server next "
              "starts.")
    return 0


def losing(lost: dict, on: str) -> list[str]:
    """What goes of the replies, of what was said of their tasks and of what was prepared for
    meetings, in a sentence for each that has something. `lost` has `replies`, `of` and `tasks` as
    `forgetting.gone_with` gives them, and `prepared` as `forgetting.removed` does. `on` is what
    they rest on."""
    said, replies = [], lost.get("replies", 0)
    if replies:
        of, one = lost["of"], replies == 1
        said.append(f"{words_lost(replies)}, because {'it rests' if one else 'they rest'} on {on}. "
                    f"{'Its' if one else 'Their'} {_tasks_stay(of)}")
    if tasks := lost.get("tasks"):
        said.append(f"What was said of {_tasks(tasks)} goes, because it rests on {on}. "
                    f"The {_tasks_stay(tasks)}")
    if prepared := lost.get("prepared"):
        said.append(f"What was prepared for {len(prepared)} meeting"
                    f"{'' if len(prepared) == 1 else 's'} goes, because it quotes {on}: "
                    f"{'; '.join(prepared)}. It can be made again from what is left.")
    return said


def words_lost(replies: int) -> str:
    """That so many replies lose their words, as a part of a sentence."""
    return "1 reply loses its words" if replies == 1 else f"{replies} replies lose their words"


def said_lost(tasks: list[int]) -> str:
    """That what was said of these tasks goes, as a part of a sentence."""
    return f"what was said of {_tasks(tasks)} goes"


def _tasks(tasks: list[int]) -> str:
    return f"{len(tasks)} task{'' if len(tasks) == 1 else 's'}"


def _tasks_stay(tasks: list[int]) -> str:
    return (f"{'task stays' if len(tasks) == 1 else 'tasks stay'}: "
            f"{engines._and([str(number) for number in tasks])}.")
