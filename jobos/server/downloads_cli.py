"""`jobos server download`: have a stretch of a recorded day built as video files, list what was
asked for, save the files somewhere, and cancel or delete a download (`jobos.server.downloads`).

Like the other managing commands these work on the server's records directly and need no server that
runs. The building does: a download that is asked for here waits until a server builds it. What is
refused has the sentence that the page is given for it.

A computer gives itself its name, so that is printed the way `tasks_cli` prints the words of a chat.
"""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import math
import os
import re
import shutil
import time
from pathlib import Path
from typing import BinaryIO

from jobos import files, paths
from jobos.client import describe
from jobos.server import clock, meetings, run, running, tasks_cli
from jobos.server.archive import GIGABYTE, MIN_FREE_GB, Archive
from jobos.server.downloads import LIMIT_GB, Downloads
from jobos.server.refused import Refused

WHY = {
    "nothing": "where there is no recording",
    "sound": "where there is sound and no picture",
    "not_kept": "whose picture is no longer kept",
    "deleted": "whose recording was deleted by a person",
}
"""What stands behind a time that is in no file, by the word for its reason (`pieces.WHY`)."""


def add_parsers(actions: argparse._SubParsersAction, guarded) -> None:
    """Add the commands to `jobos server`. `guarded` turns what is refused into one line on the
    terminal, as it does for the other commands."""
    download = actions.add_parser(
        "download", help="keep a stretch of a recorded day as a video file",
        description="Keep a stretch of a recorded day as a video file with its sound. The running "
                    "server builds it, and keeps it until it is deleted.")
    of = download.add_subparsers(dest="download_action", metavar="ACTION", required=True)

    add = of.add_parser(
        "add", help="have a file of a stretch built",
        description="Have a file of a stretch built. It says what the file will hold and asks "
                    "first. The file begins where the picture can be cut, which can be some "
                    "seconds before the stretch.")
    add.add_argument("job")
    stretch = add.add_mutually_exclusive_group(required=True)
    stretch.add_argument("--last", metavar="DURATION",
                         help="the stretch from this long ago to now, such as 15m, 90s or 2h")
    stretch.add_argument("--from", dest="begin", metavar="MOMENT",
                         help="the stretch from this moment on, given as for "
                              "`jobos server frame --at`: in the job's time, or with an offset "
                              "as in 2026-03-14T10:17+00:00")
    stretch.add_argument("--meeting", metavar="ID",
                         help="the stretch of a meeting, by its identifier as "
                              "`jobos server meetings` shows it")
    add.add_argument("--to", dest="end", metavar="MOMENT",
                     help="with --from: where the stretch ends, given in the same way (default: "
                          "now)")
    add.add_argument("--client", metavar="COMPUTER",
                     help="which computer, by its name or its identifier, when several recorded "
                          "then")
    add.add_argument("--yes", action="store_true", help="have it built without asking")
    add.set_defaults(run=guarded(_add), refuse=add.error, day=None)

    listing = of.add_parser("list", help="list the downloads of a job, and how each stands")
    listing.add_argument("job")
    listing.add_argument("--json", action="store_true")
    listing.set_defaults(run=guarded(_list))

    save = of.add_parser(
        "save", help="copy the files of a download to a directory",
        description="Copy the files of a finished download to a directory, each with a text "
                    "beside it that says what is in it at which place. No file is replaced.")
    save.add_argument("job")
    _number(save)
    save.add_argument("--into", metavar="DIRECTORY", default=".",
                      help="where to put them (default: the current directory)")
    save.set_defaults(run=guarded(_save))

    cancel = of.add_parser("cancel", help="take back a download that is not finished")
    cancel.add_argument("job")
    _number(cancel)
    cancel.set_defaults(run=guarded(_cancel))

    delete = of.add_parser("delete", help="delete a download with its files; the recordings stay")
    delete.add_argument("job")
    _number(delete)
    delete.set_defaults(run=guarded(_delete))


def _number(parser: argparse.ArgumentParser) -> None:
    def number(text: str) -> int:
        if not re.fullmatch("[1-9][0-9]{0,17}", text):
            raise ValueError
        return int(text)

    parser.add_argument("number", metavar="NUMBER", type=number,
                        help="its number, as `jobos server download list` shows it")


@contextlib.contextmanager
def _downloads(job: str):
    """The downloads of this computer's server by its settings, for one command about a job that
    exists."""
    dirs = paths.dirs()
    with tasks_cli._records(job) as store:
        settings = run.command_settings(dirs)
        yield Downloads(store, Archive(dirs.data, settings.get("min_free_gb", MIN_FREE_GB)),
                        str(settings.get("ffmpeg") or "ffmpeg"),
                        settings.get("downloads_gb", LIMIT_GB))


@contextlib.contextmanager
def _or(action: str, args: argparse.Namespace):
    """Name the command for a download that stands otherwise than this one takes it."""
    try:
        yield
    except Refused as refused:
        if refused.code != "not_so":
            raise
        raise ValueError(f"{refused} with `jobos server download {action} {args.job} "
                         f"{args.number}`") from None


def _add(args: argparse.Namespace) -> int:
    """Say what a file of the stretch would hold, ask, and ask for it."""
    # The module of the commands imports this one, and the setup imports that.
    from jobos.server import cli
    from jobos.setup import Terminal

    if args.end is not None and args.begin is None:
        args.refuse("--to goes with --from")
    terminal = Terminal()
    with _downloads(args.job) as kept:
        by = clock.of(kept.store, args.job)
        paired = [client for client in kept.store.clients() if client.job == args.job]
        clients = None if args.client is None else cli._computer(args.client, paired)
        if args.meeting is None:
            first, last = cli._asked_stretch(args, int(time.time()), by, sure=True)
        else:
            # The records can end one that still goes on at a time that is not over yet.
            meeting = meetings.so_far(kept.store, kept.store.meeting(args.job, args.meeting))
            first, last = meeting["start"], meeting["end"]
            clients = clients or [meeting["client"]]
        if not args.yes and not terminal.interactive():
            raise ValueError("nobody is there to be asked whether the file is to be built. "
                             "`--yes` has it built without the question")
        try:
            plan = kept.plan(args.job, first, last, clients)
        except Refused as refused:
            if refused.code != "several_clients":
                raise
            raise ValueError(cli._several(refused.more["clients"], paired)) from None
        for line in _planned(plan, by):
            terminal.say(line)
        if not args.yes and not cli._agreed(terminal, "Build it? [y/N]"):
            terminal.say("Nothing is built.")
            return 1
        made, _ = kept.ask(args.job, first, last, plan["clients"], "command")
    builds = ("The running server builds it." if running.find(paths.dirs()) else
              "No server runs on this computer now. It is built when one does: jobos server run")
    terminal.say(f"Download {made['number']} of {args.job} is asked for. {builds}")
    terminal.say(f"Where it stands: jobos server download list {args.job}")
    return 0


def _planned(plan: dict, by: clock.Clock) -> list[str]:
    """What the person is told before a file is built, line by line. This is what he agrees to, so
    both ends have their offsets, and the last line says whose clock that is."""
    before = plan["from"] - math.floor(plan["begins"])
    cut = (f", {before} second{'' if before == 1 else 's'} before the stretch, because the picture "
           "can be cut there," if before > 0 else "")
    return [f"The file begins at {by.written(plan['begins'], sure=True)}{cut} and ends at "
            f"{by.written(plan['ends'], sure=True)}. It takes up to about {_about(plan['size'])}.",
            *(f"Not in it: {_missing(gap, by)}." for gap in plan["gaps"]),
            *filter(None, [by.said()])]


def _about(count: int) -> str:
    """The size of a file that is still to be made, which is no more than an estimate."""
    return describe.size(count) if count >= GIGABYTE else f"{max(1, round(count / 1e6))} MB"


def _missing(gap: dict, by: clock.Clock) -> str:
    """A time that is in no file, and why. It has no date, because a stretch is four hours long at
    the most."""
    return (f"{by.written(gap['from'], '%H:%M:%S')} to {by.written(gap['to'], '%H:%M:%S')}, "
            f"{WHY[gap['why']]}")


def _list(args: argparse.Namespace) -> int:
    with _downloads(args.job) as kept:
        by = clock.of(kept.store, args.job)
        found, taken = kept.listed(args.job), kept.taken()
        names = {client.id: client.name for client in kept.store.clients()}
    if args.json:
        print(json.dumps({"downloads": found, "taken": taken, "most": kept.limit}, indent=2))
        return 0
    if not found:
        print(f"{args.job} has no download.")
        return 0
    wide = len(str(found[0]["number"]))
    for one in found:
        computer = " and ".join(dict.fromkeys(names[client] for client in one["clients"]))
        tasks_cli._say(f"{one['number']:<{wide}}  {by.span(one['first'], one['last'])}  "
                       f"{tasks_cli._line(computer)}  {_stands(one, by)}")
    saved = (f" Save one with: jobos server download save {args.job} NUMBER"
             if any(one["state"] == "ready" for one in found) else "")
    print(f"The downloads of all jobs take {describe.size(taken)} of {kept.limit // GIGABYTE} GB, "
          f"with what is reserved for those that are not built yet.{saved}")
    tasks_cli._say_whose(by)
    return 0


def _stands(one: dict, by: clock.Clock) -> str:
    """How a download stands, in the words of the page."""
    if one["state"] == "ready":
        more = [by.written(file["begins"], "%H:%M:%S") for file in one["files"][1:]]
        return describe.size(one["bytes"]) + (
            f" in {len(more) + 1} files, because the picture changed its form at "
            f"{' and at '.join(more)}" if more else "")
    return {"waiting": "waits", "running": f"is being built, {one['done']} of {one['count']}",
            "failed": f"failed: {one['reason']}"}.get(one["state"], one["state"])


def _save(args: argparse.Namespace) -> int:
    """Copy the files, each with its text. All of the names are looked at before the first is
    written, and nothing stays of a copy that was cut off."""
    into = Path(args.into)
    if not into.is_dir():
        raise ValueError(f"there is no directory {into}")
    with _downloads(args.job) as kept:
        by = clock.of(kept.store, args.job)
        made = kept.entry(args.job, args.number)
        names = [kept.file(args.job, args.number, file)[1]
                 for file in range(1, len(made["files"] or [0]) + 1)]
        for name in names:
            for target in (into / name, _beside(into / name)):
                if os.path.lexists(target):
                    raise ValueError(f"{target.name} is there already")
        written: list[Path] = []
        try:
            for file, name in enumerate(names, 1):
                found = kept.opened(args.job, args.number, file)
                if found is None:
                    raise ValueError(f"a file of download {args.number} is not there any more")
                with found[0] as source:
                    _copy(source, into / name, written)
                text = "\n".join(_within(made, file, by)) + "\n"
                _copy(io.BytesIO(text.encode("utf-8")), _beside(into / name), written)
        except BaseException:
            for target in written:
                files.remove(target)
            raise
    for file, name in enumerate(names):
        print(f"{into / name}  ({describe.size(made['files'][file]['bytes'])})")
        print(f"{_beside(into / name)}  (which moment each part of it shows)")
    return 0


def _beside(target: Path) -> Path:
    """Where the text of a saved file goes."""
    return target.with_suffix(".txt")


def _copy(source: BinaryIO, target: Path, written: list[Path]) -> None:
    """Write a new file for this account alone, and note it in `written` once it is there. What is
    saved are recordings of a screen, and the directory can be one that others read."""
    try:
        handle = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_BINARY", 0),
                         0o600)
        written.append(target)
        with os.fdopen(handle, "wb") as out:
            shutil.copyfileobj(source, out, 1024 * 1024)
    except FileExistsError:
        raise ValueError(f"{target.name} is there already") from None
    except OSError as error:
        raise ValueError(f"{target.name} cannot be written: {error.strerror or error}") from None


def _within(made: dict, file: int, by: clock.Clock) -> list[str]:
    """What is in a file of a download, as the page has it: a line for each piece, with its place in
    the file, the moment that it shows there and what is missing before it, and one for the end of
    the file, with what of the stretch is missing behind that. The last line says whose clock the
    times are by, because the text goes with the file to wherever a person takes it."""
    def line(second: float, moment: float, what: str, gaps: list[dict]) -> str:
        return (f"{_place(second)}  {by.written(moment)}{what}"
                + "".join(f", not in it: {_missing(gap, by)}" for gap in gaps))

    whole = made["files"][file - 1]
    parts = [piece for piece in made["pieces"] if piece["file"] == file]
    ends = parts[-1]["second"] + whole["ends"] - parts[-1]["moment"]
    return [*(line(piece["second"], piece["moment"], "", piece["gap"]) for piece in parts),
            line(ends, whole["ends"], ", the end", whole["gap"]),
            *filter(None, [by.said()])]


def _place(second: float) -> str:
    """A place in a file as a player shows it, 0:05:05."""
    minutes, seconds = divmod(math.floor(second), 60)
    return f"{minutes // 60}:{minutes % 60:02}:{seconds:02}"


def _cancel(args: argparse.Namespace) -> int:
    with _downloads(args.job) as kept, _or("delete", args):
        kept.cancel(args.job, args.number, "command")
    print(f"Canceled the download {args.number} of {args.job}.")
    return 0


def _delete(args: argparse.Namespace) -> int:
    with _downloads(args.job) as kept, _or("cancel", args):
        left = kept.delete(args.job, args.number, "command")
    if left:
        print("A program has a file of it open. The running server removes it when that program "
              "has let go.")
        return 1
    print(f"Deleted the download {args.number} of {args.job}. The recordings that it was made from "
          "stay.")
    return 0
