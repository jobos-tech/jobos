"""`jobos server drafts`, and what the commands say of the replies to colleagues that lose their
words (`jobos.server.forgetting`)."""

from __future__ import annotations

import argparse
import re
import time

from jobos import paths
from jobos.server import engines, forgetting, run
from jobos.server.store import Store


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    drafts = actions.add_parser("drafts", help="take out the words of the replies that an agent "
                                               "drafted for a job, and what was said of its tasks")
    drafts.add_argument("job")
    drafts.add_argument(
        "--forget", metavar="NUMBER|all", required=True,
        help="take out the words of the replies to the task with this number, or of all replies of "
             "the job, also of one that you have not sent yet, and what was said of the task, or "
             "of all tasks: what is asked, what is missing for an answer and what is to be done, "
             "also a note that you gave one yourself. What they rest on goes with them. The tasks "
             "stay with the messages of your colleagues, and so does how and when a reply was sent")
    drafts.set_defaults(run=guarded(_forget))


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
    """What goes of the replies and of what was said of their tasks, in a sentence for each of the
    two that has something. `lost` has `replies`, `of` and `tasks` as `forgetting.gone_with` gives
    them, and `on` is what they rest on."""
    said, replies = [], lost.get("replies", 0)
    if replies:
        of, one = lost["of"], replies == 1
        said.append(f"{words_lost(replies)}, because {'it rests' if one else 'they rest'} on {on}. "
                    f"{'Its' if one else 'Their'} {_tasks_stay(of)}")
    if tasks := lost.get("tasks"):
        said.append(f"What was said of {_tasks(tasks)} goes, because it rests on {on}. "
                    f"The {_tasks_stay(tasks)}")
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
