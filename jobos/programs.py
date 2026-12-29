"""Finding the programs that JobOS starts, and starting them without a window.

JobOS works through programs of the system, `ffmpeg` above all. A setting names such a
program by its path, or by a name that is looked up on the `PATH`.

On Windows a name that is not on the `PATH` is also looked for in the directory in which
`winget` links what it installs, because a program that was started before the installation
may lack that directory on its `PATH`. Where `winget` makes no link, it puts the package's own
directory on the `PATH`, and writes that path wrongly where the name of the account has a letter
outside ASCII: no terminal finds the program then, however new it is. So `ffmpeg` and `ffprobe`
are looked for in their package as well. Whoever starts a program starts the path that `find`
returns.

A program of Windows itself, such as `taskkill`, is started by the path that `of_windows`
returns.

Windows also gives a console program a window of its own when the process that starts it
has no console, as a server or a recorder that was started at login has none. The window
stands on the screen for as long as the program runs. `quiet` is what a start is given so
that none opens.
"""

from __future__ import annotations

import os
import re
import shutil
import sys
from pathlib import Path

FFMPEG = "Gyan.FFmpeg_*/*/bin"
"""Where the programs of ffmpeg lie below the directory in which winget unpacks its packages: in
that of the package which JobOS names to a person, in a folder with the version in its name, such
as `ffmpeg-9.1-full_build`."""


def find(name: str, platform: str | None = None) -> str | None:
    """The path by which to start the program that `name` names; None when it is not here.

    `name` is a path, or a name to look up on the `PATH`. On Windows a name that is not
    found there is looked for among the links of winget, and then in its package of ffmpeg.
    `platform` is this system, unless the caller answers for another one.
    """
    found = shutil.which(name)
    if found or (platform or sys.platform) != "win32" or os.path.dirname(name):
        return found
    local = os.environ.get("LOCALAPPDATA")
    if not local:
        return None
    winget = Path(local, "Microsoft", "WinGet")
    # A link is named as its command is typed, with the suffix of a program.
    file = name if Path(name).suffix else name + ".exe"
    link = winget / "Links" / file
    return str(link) if link.is_file() else _unpacked(winget / "Packages", file)


def _unpacked(packages: Path, file: str) -> str | None:
    """The program `file` from winget's package of ffmpeg; None where that has none. An upgrade
    can leave the folder of an older version, so the newest that has the program is taken."""
    found = [there / file for there in packages.glob(FFMPEG) if (there / file).is_file()]
    return str(max(found, key=_version)) if found else None


def _version(program: Path) -> list[int]:
    """The numbers in the name of the folder that has the `bin` with this program in it."""
    return [int(number) for number in re.findall(r"\d+", program.parent.parent.name)]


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
