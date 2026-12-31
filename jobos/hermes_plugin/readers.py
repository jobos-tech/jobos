"""Chats whose answers are read by somebody who may see what was recorded, and neither the tasks and
the replies of the job nor change anything in it.

The server begins such a chat in a directory of its own (`section.FOR_READERS`). The tools of
`WITHHELD` refuse there. To ask the model to leave them alone would not be enough: the question
itself can ask it for the opposite. In which directory a chat works is Hermes's own word, asked at
each call, and nothing that a model writes or reads can change it.

A gateway keeps the plugin that it loaded, so one that began before an update has a plugin that
refuses nothing. The server asks no such question of it. It knows the others by their marks: a
plugin that refuses leaves one for the process that loaded it (`arrange`), and leaves none in a
Hermes that cannot say where a chat works. The autopilot goes by the same mark: what a turn may not
do without a yes of the person (`outward`) is refused since the same version.
"""

from __future__ import annotations

import atexit
import contextlib
import contextvars
import os
import threading
from typing import Callable

from . import following, section, tasks

WITHHELD = (*tasks.OF_TASKS, *tasks.KEEPING, "jobos_outcome")
"""The tools that refuse in such a chat: those that give the tasks with their replies, and those
that store something, also what came of a task that the agent works."""

REFUSED = ("Whoever asks in this chat may read what was recorded, and may neither see the tasks "
           "and the replies of this job nor change anything in it, so this tool does not answer "
           "here. The owner and the admins of the bot have these.")
"""What they answer there."""

NOT_TOLD = ("Hermes did not say in which chat this is ({why}), and it can be one whose reader may "
            "not see the tasks of this job, so this tool does not answer.")
"""What they answer where it cannot be told. Hermes names the run of a scheduled job by itself, so
the daily pass is not held up by it."""

PLACE = "readers"
"""The name of the directory of the marks, beside the server's state file."""

THREAD = "jobos-readers"


def mark(agent: str, process: int) -> str:
    """The name of the mark for a process that has the plugin of the agent with this name."""
    return f"{agent}-{process}"


def refusal(ctx, settings: dict, tool: str) -> str | None:
    """Why a tool does not answer this call, and None where it does. A Hermes that has no such call
    is asked no question of a reader, because the plugin leaves no mark in it."""
    if tool not in WITHHELD or not hasattr(ctx, "session_cwd"):
        return None
    try:
        where = section.place_of(settings, {"cwd": ctx.session_cwd()})
    except Exception as error:
        return None if _is_a_run(ctx) else NOT_TOLD.format(why=type(error).__name__)
    return REFUSED if where == section.FOR_READERS else None


def _is_a_run(ctx) -> bool:
    try:
        return ctx.current_cron_execution() is not None
    except Exception:
        return False


def arrange(ctx, settings: Callable[[], dict]) -> None:
    """Leave the mark of this process, in a thread, because Hermes gives up a plugin whose load
    waits for something. Never raises."""
    if hasattr(ctx, "session_cwd"):
        with contextlib.suppress(Exception):
            threading.Thread(target=contextvars.copy_context().run, args=(_note, ctx, settings),
                             name=THREAD, daemon=True).start()


def _note(ctx, settings: Callable[[], dict]) -> None:
    """The mark goes with the process and with the plugin. That of a process that was killed is
    taken away by the server. The state directory is never made here: a gateway that runs on after
    `jobos uninstall` would make it anew."""
    with contextlib.suppress(Exception):
        home, place = following.HOME, section.asked_in(settings(), PLACE)
        if place is None:
            return
        with contextlib.suppress(FileExistsError):
            place.mkdir(mode=0o700)
        own = place / mark(home.name if home.parent.name == "profiles" else "default", os.getpid())

        def gone() -> None:
            with contextlib.suppress(OSError):
                own.unlink()

        atexit.register(gone)
        ctx.on_unload(gone)
        own.touch(mode=0o600)
