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

On a Windows that has no `winget` JobOS fetches ffmpeg itself (`jobos.own_ffmpeg`), into a directory
of its own that is on nobody's `PATH` (`fetched`). It is looked for there last.

On a Mac a name that is not on the `PATH` is also looked for where Homebrew links its programs. The
terminal in which Homebrew was installed does not have that directory on its `PATH`, launchd gives
it to nothing that it starts, and a command that is given over SSH can lack it.

A Hermes agent brings programs of its own, an ffmpeg among them, and puts them on the `PATH` of its
shell and of no other. Their paths have the version in them. JobOS is often installed from that
shell, and works long after it: what it took there would be missing at the next login, or on the day
on which the agent has another version. So `find` passes over what lies in the home of an agent.

A program of Windows itself, such as `taskkill`, is started by the path that `of_windows`
returns.

Windows also gives a console program a window of its own when the process that starts it
has no console, as a server or a recorder that was started at login has none. The window
stands on the screen for as long as the program runs. `quiet` is what a start is given so
that none opens.

On Linux and on a Mac a program of JobOS makes its files closed to the other accounts of the
computer (`close_files`), and what it starts takes that over: an ffmpeg writes the recordings. The
files of Hermes, of uv and of a browser are not JobOS's. `of_the_person` is what their start is
given, so that they make them as they would without JobOS.

Windows looks for a program first in the directory in which somebody types, and so does Python for
it. `which` passes that directory over, and `look_on_the_path_alone` has Windows do the same.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import sys
from collections.abc import Mapping
from pathlib import Path

from jobos import paths

FFMPEG = "Gyan.FFmpeg_*/*/bin"
"""Where the programs of ffmpeg lie below the directory in which winget unpacks its packages: in
that of the package which JobOS names to a person, in a folder with the version in its name, such
as `ffmpeg-9.1-full_build`."""

HOMEBREW = ("/opt/homebrew/bin", "/usr/local/bin")
"""Where Homebrew links the programs that it installs, and itself: on a Mac with Apple silicon, and
on one with an Intel processor, for which its installer is no longer made."""


CLOSED = 0o077
"""The umask with which a program of JobOS makes files: other accounts can do nothing with them."""

UMASK = "JOBOS_UMASK"
"""The variable in which one program of JobOS hands the umask of the person on to the next."""


def close_files() -> None:
    """Have every file that this process makes from now on, and every program that it starts, be
    closed to the other accounts of this computer. The directory is the person's to choose, and one
    on another disk is often open to everybody.

    A program of JobOS does this before it makes a file. The umask that it finds is the person's,
    unless another program of JobOS has started it: then that one has handed theirs on. On Windows
    a mode says nothing, and a file takes its rights from the directory in which it is made."""
    if os.name == "posix":
        found = os.umask(CLOSED)
        if found != CLOSED or _handed_on() is None:
            os.environ[UMASK] = f"{found:03o}"


def _handed_on() -> int | None:
    handed = os.environ.get(UMASK, "")
    return int(handed, 8) if re.fullmatch("[0-7]{3}", handed) else None


def of_the_person() -> dict:
    """What `subprocess` is given for the start of a program whose files are not JobOS's: the umask
    of the person. Nothing where this process is no program of JobOS."""
    theirs = _handed_on() if os.name == "posix" else None
    return {} if theirs is None else {"umask": theirs}


@contextlib.contextmanager
def as_the_person():
    """The same for this process itself, while it goes on as such a program or has Python start
    one."""
    before = os.umask(CLOSED)
    os.umask(of_the_person().get("umask", before))
    try:
        yield
    finally:
        os.umask(before)


FETCHED = "ffmpeg"
"""The name of the directory in which JobOS has the ffmpeg that it has fetched itself."""


PATH_ALONE, OF_JOBOS = "NoDefaultCurrentDirectoryInExePath", "jobos"
"""The variable at which Windows looks for a program on the `PATH` alone, and the value by which
JobOS knows that no person has set it. Windows asks only whether it is there."""


def look_on_the_path_alone() -> None:
    """Have neither this process nor what it starts take a program out of the directory in which
    somebody types. Windows looks there first. So a file that somebody else has put into a folder,
    such as that of the downloads, would be started under the name of ffmpeg or uv."""
    if os.name == "nt":
        os.environ.setdefault(PATH_ALONE, OF_JOBOS)


def which(name: str, path: str | None = None) -> str | None:
    """`shutil.which` without the present directory, into which that one looks first on Windows:
    before Python 3.12 whatever `PATH_ALONE` says, and later still for an empty place on the `PATH`.
    A name with a directory in it says itself where the program is."""
    found = shutil.which(name, path=path)
    if (os.name != "nt" or found is None or os.path.dirname(name)
            or os.path.dirname(found) not in ("", os.curdir)):
        return found
    return on_the_path(name, os.environ if path is None else {**os.environ, "PATH": path})


def on_the_path(name: str, environment: Mapping[str, str]) -> str | None:
    """The file that Windows would start under this name in this environment: one on its `PATH`, by
    the endings of its `PATHEXT` where the name has none of these. `shutil.which` takes the endings
    of its own process, and a file of the present directory first.

    It is a whole path, also for a name like `./tool`: the shell that runs a `.cmd` file takes a
    slash for the beginning of an option.
    """
    own = {key.upper(): value for key, value in environment.items()}
    endings = list(filter(None, own.get("PATHEXT", os.pathsep.join(
        (".COM", ".EXE", ".BAT", ".CMD"))).split(os.pathsep)))
    names = [name]
    if not name.lower().endswith(tuple(ending.lower() for ending in endings)):
        # A name with another ending is a file that Windows says something of when it is started.
        names = [name + ending for ending in endings] + names * bool(os.path.splitext(name)[1])
    places = [""] if os.path.dirname(name) else filter(None, own.get("PATH", "").split(os.pathsep))
    return next((os.path.abspath(at) for place in places for one in names
                 if os.path.isfile(at := os.path.join(place, one))), None)


def fetched(platform: str | None = None) -> Path:
    """The directory of the ffmpeg that JobOS has fetched itself. It is in the state directory, with
    all else that can be brought again and that no recording is lost with: `jobos uninstall` removes
    it with the first yes. A second copy of JobOS has one of its own, so neither takes it from the
    other."""
    return paths.dirs(platform=platform).state / FETCHED


def find(name: str, platform: str | None = None, path: str | None = None) -> str | None:
    """The path by which to start the program that `name` names; None when it is not here.

    `name` is a path, or a name to look up on the `PATH`: that of this process, unless the caller
    gives another one as `path`. What belongs to a Hermes agent is passed over there. On Windows a
    name that is not found is looked for among the links of winget, then in its package of ffmpeg
    and then in what JobOS has fetched, and on a Mac where Homebrew links its programs. `platform`
    is this system, unless the caller answers for another one.
    """
    found, system = _which(name, path), platform or sys.platform
    if found or os.path.dirname(name):
        return found
    if system == "darwin":
        return _which(name, os.pathsep.join(HOMEBREW))
    if system != "win32":
        return None
    # A link is named as its command is typed, with the suffix of a program.
    file = name if Path(name).suffix else name + ".exe"
    if local := os.environ.get("LOCALAPPDATA"):
        winget = Path(local, "Microsoft", "WinGet")
        link = winget / "Links" / file
        found = str(link) if link.is_file() else _unpacked(winget / "Packages", file)
        if found:
            return found
    own = fetched(system) / file
    return str(own) if own.is_file() else None


def of_hermes(name: str) -> str | None:
    """The program of a Hermes agent that this process would start by `name` and that `find` passes
    over. None where the name is a path or leads to no such program."""
    found = None if os.path.dirname(name) else which(name)
    return found if found and _is_hermes(found) else None


def _which(name: str, path: str | None) -> str | None:
    """`which` without the programs of a Hermes agent. A path that somebody has named is taken
    wherever it leads."""
    found = which(name, path)
    if not found or os.path.dirname(name) or not _is_hermes(found):
        return found
    places = (os.environ.get("PATH", "") if path is None else path).split(os.pathsep)
    behind = (which(name, place) for place in places)
    return next((found for found in behind if found and not _is_hermes(found)), None)


def _is_hermes(program: str) -> bool:
    """Whether a program lies in the home of a Hermes agent, itself or what it is a link to. The
    home is the one that `HERMES_HOME` names or the one that Hermes takes without it, which on
    Windows is in the local data of the account."""
    local = os.environ.get("LOCALAPPDATA")
    homes = (os.environ.get("HERMES_HOME"), "~/.hermes", local and os.path.join(local, "hermes"))
    real = Path(os.path.realpath(program))
    return any(real.is_relative_to(os.path.realpath(os.path.expanduser(home)))
               for home in homes if home)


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
    return _beside(ffmpeg, "ffprobe")


def ffmpeg_for(ffprobe: str) -> str:
    """The `ffmpeg` that belongs to an `ffprobe`, found as `ffprobe_for` finds the other one."""
    return _beside(ffprobe, "ffmpeg")


def _beside(program: str, name: str) -> str:
    there = Path(find(program) or program)
    beside = there.with_name(name + there.suffix)
    return str(beside) if beside.exists() else find(name) or name
