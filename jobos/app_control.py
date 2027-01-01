"""The command `jobos` on a Windows that runs only programs that it trusts.

Smart App Control, which a new Windows 11 has, runs a program where Microsoft's service takes it for
safe, or where a certificate that Windows trusts has signed it. uv writes `jobos.exe` anew on each
computer. Nobody has signed that file and the service has never seen it, so Windows refuses it. The
Python of python.org is signed. `install.ps1` puts JobOS on that one there, and whatever JobOS
starts by itself it starts with Python and `-m`.

What is left is the command that a person types. Two files that are no programs can stand for it in
the place of `jobos.exe`, and call the Python of the tool: `jobos.cmd`, which PowerShell and cmd
find by the name `jobos`, and `jobos`, a script for the sh of Git Bash, which does not find the
other one by that name.

`jobos.cmd` has a price. Windows gives the line that starts it to cmd, and cmd takes that line apart
before it opens the file, so nothing in the file can help. PowerShell puts a word without a blank
into the line as it stands, and a quotation mark in a word without a sign that it belongs to the
text. A `&` or a `|` in the one, or behind the other, then ends the command, and cmd runs what
follows as another one. A text that somebody else has written can have both.

So these files are put there only where nothing else works: where Smart App Control is on and uv has
just written `jobos.exe`. uv does that at every install, and at an upgrade to another version of the
package. A `jobos.exe` that was there before stays, because Windows keeps to what it has decided
about a file, also from the time in which it only watched. `install.ps1` runs this module where it
has had uv write the file, and `jobos update --finish` does the same, with which the window of
`jobos update` and of `jobos words install` ends.
"""

from __future__ import annotations

import contextlib
import os
import shlex
import subprocess
import sys
from pathlib import Path

from jobos import about, autostart, files

KEY, VALUE = r"SYSTEM\CurrentControlSet\Control\CI\Policy", "VerifiedAndReputablePolicyState"
"""Where Windows keeps the state of Smart App Control. Every account may read it."""

ON, EVALUATION = 1, 2
"""What it can be beside 0, which is off. In the evaluation Windows refuses nothing. It watches what
runs on the computer, and then switches Smart App Control on or off by itself."""

COMMANDS = ("jobos.cmd", "jobos")


def state() -> int:
    """The state of Smart App Control: `ON`, `EVALUATION`, or 0 where it is off or not there."""
    if autostart._system() != "win32":
        return 0
    winreg = autostart._winreg()
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, KEY) as key:
            found = winreg.QueryValueEx(key, VALUE)[0]
    except OSError:
        return 0            # a Windows without it
    return found if found in (ON, EVALUATION) else 0


def _commands() -> list[Path]:
    """Where the two files stand: in uv's directory for commands, as uv's receipt of this JobOS
    names it. None where JobOS is no tool of uv's."""
    place = about.tool_places().get("UV_TOOL_BIN_DIR")
    return [Path(place, name) for name in COMMANDS] if place else []


def standing() -> list[Path]:
    """Those of the two files that are there. uv knows nothing of them, and leaves them when it
    removes JobOS."""
    return ([file for file in _commands() if file.is_file()]
            if autostart._system() == "win32" else [])


def written() -> int | None:
    """When `jobos.exe` was written, in billionths of a second. By this a command tells whether uv
    has written it anew since: to start it for that would show the person how Windows refuses it.
    None where there is none, as after an exchange and on another system."""
    try:
        return _commands()[0].with_suffix(".exe").stat().st_mtime_ns
    except (IndexError, OSError):
        return None


def _python() -> tuple[str, str]:
    """The Python of the tool, as the name of a variable of Windows and what follows its value, or
    as no name and the whole path. cmd reads its files in the code page of the console. That knows
    few letters, and the name of the person can have others."""
    python = os.path.join(sys.prefix, "Scripts", "python.exe")
    for name in ("APPDATA", "LOCALAPPDATA", "USERPROFILE"):
        value = os.environ.get(name)
        if value and os.path.normcase(python).startswith(os.path.normcase(value + os.sep)):
            return name, python[len(value):]
    return "", python


def renewed() -> None:
    """uv has written `jobos.exe` anew: have the command `jobos` answer all the same.

    In the evaluation Windows refuses nothing yet, and decides about a program when it first runs.
    So this one runs once. It would else be new to Windows on the day on which that switches Smart
    App Control on.

    Where that is on, the two files are put in the place of the program. A tool whose path cmd may
    not read keeps it. Raises `OSError` where that cannot be done.

    cmd asks a person who has pressed Ctrl-C whether to end the file as well. It asks nothing once
    it has left that, so the line goes to a label that is not there first. The rest of the line runs
    all the same."""
    found, commands = state(), _commands()
    if not (found and commands):
        return
    program, (name, path) = commands[0].with_suffix(".exe"), _python()
    if found == EVALUATION:
        with contextlib.suppress(OSError, subprocess.TimeoutExpired):
            subprocess.run([str(program), "--version"], stdin=subprocess.DEVNULL,
                           capture_output=True, timeout=60)
        return
    if not path.isascii():
        return
    called = f"%{name}%" if name else ""
    batch = f'@goto #_# 2>nul || "{called}{path.replace("%", "%%")}" -P -m jobos %*\r\n'
    called = f'"${name}"' if name else ""
    script = f'#!/bin/sh\nexec {called}{shlex.quote(Path(path).as_posix())} -P -m jobos "$@"\n'
    for file, text in zip(commands, (batch, script)):
        files.write_atomic(file, text)
    files.remove(program)


if __name__ == "__main__":
    renewed()
