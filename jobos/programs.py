"""Finding the programs that JobOS starts, and starting them without a window.

JobOS works through programs of the system, `ffmpeg` above all. A setting names such a
program by its path, or by a name that is looked up on the `PATH`.

On Windows a name that is not on the `PATH` is also looked for in the directory in which
`winget` links what it installs, because a program that was started before the installation
may lack that directory on its `PATH`. Where `winget` makes no link and puts the package's
own directory on the `PATH`, only the `PATH` leads to it. Whoever starts a program starts
the path that `find` returns.

A program of Windows itself, such as `taskkill`, is started by the path that `of_windows`
returns.

Windows also gives a console program a window of its own when the process that starts it
has no console, as a server or a recorder that was started at login has none. The window
stands on the screen for as long as the program runs. `quiet` is what a start is given so
that none opens.
"""

from __future__ import annotations

import os
import shutil
import sys
from pathlib import Path


def find(name: str, platform: str | None = None) -> str | None:
    """The path by which to start the program that `name` names; None when it is not here.

    `name` is a path, or a name to look up on the `PATH`. On Windows a name that is not
    found there is looked for among the links of winget. `platform` is this system, unless
    the caller answers for another one.
    """
    found = shutil.which(name)
    if found or (platform or sys.platform) != "win32" or os.path.dirname(name):
        return found
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return None
    # A link is named as its command is typed, with the suffix of a program.
    link = Path(local, "Microsoft", "WinGet", "Links",
                name if Path(name).suffix else name + ".exe")
    return str(link) if link.is_file() else None


def of_windows(name: str) -> str:
    """How to start the program of Windows itself that `name` names without its suffix: by
    its path in the system's own directory.

    Windows looks for a program that is named without a path in the directory of the program
    that starts it and in the current directory before it looks in its own. A file of that
    name which lay there would be started in its place. Where `SystemRoot` is not set, or
    the system's directory has no such program, the answer is the bare name.
    """
    root = os.environ.get("SystemRoot")
    program = Path(root, "System32", f"{name}.exe") if root else None
    return str(program) if program and program.is_file() else name


NO_WINDOW = 0x08000000
"""`CREATE_NO_WINDOW` of Windows. `subprocess` has the name on Windows alone."""


def quiet(platform: str | None = None) -> dict:
    """The keyword arguments with which `subprocess` starts a program so that Windows
    opens no console window for it; none on any other system. `platform` is this system,
    unless the caller answers for another one."""
    if (platform or sys.platform) != "win32":
        return {}
    return {"creationflags": NO_WINDOW}


def ffprobe_for(ffmpeg: str) -> str:
    """The `ffprobe` that belongs to an `ffmpeg`, by which to start it: the one beside the
    ffmpeg that `find` finds, else the one that is found by its own name.

    Where there is neither, the answer is the bare name, so that whoever starts it can say
    what is missing.
    """
    program = Path(find(ffmpeg) or ffmpeg)
    beside = program.with_name("ffprobe" + program.suffix)
    return str(beside) if beside.exists() else find("ffprobe") or "ffprobe"
