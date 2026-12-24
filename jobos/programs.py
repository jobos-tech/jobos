"""Finding the programs that JobOS starts, and starting them without a window.

JobOS works through programs of the system, `ffmpeg` above all. A setting names such a
program by its path, or by a name that is looked up on the `PATH`.

On Windows one more place is looked into. `winget` puts the commands of what it installs
into one directory of links, and adds that directory to the `PATH` of programs started
afterward. The terminal it ran in does not have it, nor does anything that terminal starts.
Right after `winget install Gyan.FFmpeg`, ffmpeg is therefore not on the `PATH` of a JobOS
started there, and Windows does not find it by its bare name either. So whoever starts a
program starts the path that `find` returns.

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
