"""The recorder: writes the screen and the sound of this computer into a ring.

`supervisor` is the part that is the same on every system. It keeps one writer per track
running, cuts the segments, prunes the ring to its size limit and writes `status.json`. A writer
is an `ffmpeg` process, on some systems fed by a second process.

What differs per system is where pictures and samples come from and when recording is allowed.
That is a capture module, chosen by `sys.platform`:

    linux     X11 through ffmpeg; Wayland through the ScreenCast portal
    macos     ScreenCaptureKit, through the helper application
    windows   Desktop Duplication through ffmpeg; WASAPI for sound

An installed Python package can bring another capture module, which the setting `capture` of
the recorder then names. `modules` finds it.

`shared` holds what the macOS and Windows modules have in common, and the module for Linux takes
its feeder of the screen from there for X11.

A capture module provides one class, `Capture(cfg, writers, die_with_parent)`. The supervisor
asks it for the arguments and feeders of each writer, tells it when a feeder ends, and asks it
on every pass whether recording is allowed now: the person is logged in at the screen, the
screen is not locked, recording is not paused and this computer is paired with a server.
"""

from __future__ import annotations

import os
import sys
from pathlib import Path


class AlreadyRunning(Exception):
    """Raised where a recorder starts while another one runs for the same ring.

    Two recorders would write the same segments and the same status file, so the one that
    starts second ends before it writes anything. Whatever started it prints this text.
    """

    def __init__(self) -> None:
        super().__init__("a recorder already runs on this computer. "
                         "`jobos client stop` ends it.")


def helper(module: str, *arguments: object, python: str | None = None) -> list[str]:
    """The command that runs a capture module's own program, for the supervisor to start.

    Some capture work has to be a process of its own (a feeder that the encoder reads from, the
    holder of a screen-sharing session). Those programs are the capture modules themselves, run
    with a verb: `helper("linux", "feed", address)`.
    """
    return [python or sys.executable, "-B", "-m", f"{__name__}.{module}", *map(str, arguments)]


def helper_environment(env: dict[str, str]) -> dict[str, str]:
    """`env` with what the Python of a helper has to know, so every helper is started in it.

    One is the import path that lets it find this package. An installed JobOS needs nothing. A
    checkout that is run in place is found through the current directory of whoever started it,
    which a child started elsewhere would not have.

    The other keeps it from taking a module out of the current directory, where it would look
    first: a person's `json.py` there would be run in the place of Python's own. `-P` says the
    same in the command, but an interpreter older than Python 3.11, as the distribution's can
    be that runs a helper, ends with an error at that option. It passes over the variable, so
    whoever starts a helper in such a one does it in a directory without files of others
    (`linux.NO_ONES`).
    """
    env["PYTHONSAFEPATH"] = "1"
    root = str(Path(__file__).resolve().parents[3])
    known = env.get("PYTHONPATH", "")
    if root not in known.split(os.pathsep):
        env["PYTHONPATH"] = os.pathsep.join(filter(None, [root, known]))
    return env

