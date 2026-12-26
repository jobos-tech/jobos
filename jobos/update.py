"""`jobos update`: make the installed JobOS the newest, and bring what runs or was copied from it in
line with what is installed.

An update replaces the files of the package and nothing else. A server and a recorder that run go
on with the code that they loaded, and what was made from an older JobOS stays as it was made. So
the command first looks how JobOS stands on this computer, and says what it found and which roles
it will end and start again.

It ends and starts what an entry for the login started, and nothing else (`jobos.autostart`). A
role that a person started by hand is theirs: it has their terminal, and only they can start it
there again. A role that does not run is not started.

What was found, and which roles the update ends, is written into a journal in the state directory
before anything is changed. An update that did not come to its end is gone on with from there.

Windows does not replace a program that runs. So there nothing may run from the directory of the
tool but this command and the roles that it will end, and where something does, the command names
it and changes nothing.
"""

from __future__ import annotations

import argparse
import os
import shutil
import sys
from pathlib import Path
from typing import NamedTuple

from jobos import about, autostart, files, paths
from jobos.client import pairing
from jobos.server import running

_NOUN = {"server": "server", "client": "recorder"}
"""What a person calls the program of each role."""

INSTALL_LINES = {
    "win32": "irm https://raw.githubusercontent.com/jobos-tech/jobos/main/install.ps1 | iex",
    "": "curl -LsSf https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | sh"}
"""The line of the README that installs JobOS, on Windows and on every other system."""

BY_OTHER_MEANS = ("After an update by other means, `jobos update --finish` brings everything that "
                  "runs or was copied from JobOS in line with it.")


def add_parser(commands: argparse._SubParsersAction) -> None:
    update = commands.add_parser(
        "update", help="bring JobOS up to date, with everything that runs or was copied from it",
        description="Bring JobOS up to date with uv, and start again from it what the entries for "
                    "the login had started. It says first what it will end and start.")
    update.set_defaults(run=_command)


class Role(NamedTuple):
    """How the server or the recorder stands on this computer."""

    runs: bool

    jobos: str | None
    """The JobOS that it runs from, as `jobos --version` gives it. None where it does not run, and
    where it does not say: then it is taken for an older one than the installed."""

    entry: bool
    """Whether the entry that starts it at login is there, switched on or not."""

    by_entry: bool
    """Whether it runs and its entry started it."""

    pid: int | None

    ended: float | None
    """When an earlier update ended it, of a role that has not run since."""


class Found(NamedTuple):
    """What `look` found."""

    installed: str
    uv: list[str] | None
    of_uv: bool
    roles: dict[str, Role]
    others: list[str]


def look(dirs: paths.Dirs) -> Found:
    """How JobOS stands on this computer: which one is installed, how uv is started, whether JobOS
    is a tool of uv's, how each role stands and, on Windows, which other programs run from the
    directory of the tool. Nothing is changed."""
    journal = read_journal(dirs)
    roles = {role: _role(dirs, role, (journal or {}).get("ends", {}).get(role))
             for role in autostart.ROLES}
    others = (_others([state.pid for state in roles.values() if state.runs])
              if autostart._system() == "win32" else [])
    return Found(about.version(), _uv(), (_environment() / "uv-receipt.toml").is_file(), roles,
                 others)


def _role(dirs: paths.Dirs, role: str, ended: float | None) -> Role:
    runs = autostart.runs(role)
    wrote = autostart._wrote(running.state_file(dirs) if role == "server" else
                             pairing.ring_dir(dirs) / "status.json") if runs else {}
    try:
        way = autostart._way(role)
        entry = way.exists()
        # launchd keeps an agent loaded whose program has ended well. A role that runs then is one
        # that a person started since, so the way is asked for a process of its own as well.
        by_entry = runs and entry and way.active() and way.alive() is not False
    except (autostart.Unsupported, OSError):
        entry = by_entry = False
    return Role(runs, wrote.get("jobos"), entry, by_entry, wrote.get("pid"),
                None if runs else ended)


def program(name: str, path: str | None = None) -> list[str] | None:
    """A program that this command runs, as the start of a command; None where there is none on
    the `PATH`, or in the directories of `path` where they are given."""
    found = shutil.which(name, path=path)
    return [found] if found else None


def _uv() -> list[str] | None:
    """uv, looked for as the install scripts look for it: on the `PATH`, and then where uv's own
    installer puts it, which is on the `PATH` only of terminals that were opened afterward."""
    places = [os.environ.get("XDG_BIN_HOME"), str(Path.home() / ".local" / "bin")]
    return program("uv") or program("uv", path=os.pathsep.join(filter(None, places)))


def _environment() -> Path:
    """The directory of the environment that this JobOS runs in. Where uv installed it, that is
    the directory of the tool, and uv keeps its receipt there."""
    return Path(sys.prefix)


# -- the programs that run, on Windows -------------------------------------------------------

def _programs() -> list[tuple[int, int, str | None]]:
    """The processes of this computer, on Windows: for each its number, the number of the process
    that started it, and the path of its program. Windows does not tell the path of every
    process, as of one of another account."""
    import ctypes
    from ctypes import byref, c_int, c_uint32, c_void_p, c_wchar

    from jobos.client.recorder.windows import function, last_error

    class Entry(ctypes.Structure):
        """PROCESSENTRY32W."""

        _fields_ = [("size", c_uint32), ("usage", c_uint32), ("pid", c_uint32),
                    ("heap", ctypes.c_size_t), ("module", c_uint32), ("threads", c_uint32),
                    ("parent", c_uint32), ("priority", c_int), ("flags", c_uint32),
                    ("name", c_wchar * 260)]

    close = function("kernel32", "CloseHandle", c_int, c_void_p)
    name_of = function("kernel32", "QueryFullProcessImageNameW", c_int, c_void_p, c_uint32,
                       c_void_p, c_void_p)

    def path_of(pid: int) -> str | None:
        # 0x1000 is PROCESS_QUERY_LIMITED_INFORMATION.
        process = function("kernel32", "OpenProcess", c_void_p, c_uint32, c_int, c_uint32)(
            0x1000, 0, pid)
        if not process:
            return None
        try:
            path, size = ctypes.create_unicode_buffer(32768), c_uint32(32768)
            return path.value if name_of(process, 0, path, byref(size)) else None
        finally:
            close(process)

    # 0x2 is TH32CS_SNAPPROCESS.
    every = function("kernel32", "CreateToolhelp32Snapshot", c_void_p, c_uint32, c_uint32)(0x2, 0)
    if every in (None, c_void_p(-1).value):
        raise ctypes.WinError(last_error())
    found, entry = [], Entry(size=ctypes.sizeof(Entry))
    try:
        more = function("kernel32", "Process32FirstW", c_int, c_void_p, c_void_p)(
            every, byref(entry))
        while more:
            found.append((entry.pid, entry.parent, path_of(entry.pid)))
            more = function("kernel32", "Process32NextW", c_int, c_void_p, c_void_p)(
                every, byref(entry))
    finally:
        close(every)
    return found


def _others(roles: list[int | None]) -> list[str]:
    """The programs that run from the directory of the tool and belong neither to this command nor
    to a role that runs, whose processes are `roles`, each with its path and its number.

    The Python of a tool is a small program there that starts the real one, which lies elsewhere
    and is the process that a role writes down. So a program belongs to a role where one of the
    two descends from the other, and to this command in the same way."""
    listed = _programs()
    parents = {pid: parent for pid, parent, _ in listed}

    def line(pid: int | None) -> list[int]:
        """The process and those that it descends from. Windows gives a number out again, so the
        line can come back to a process that is in it."""
        found: list[int] = []
        while pid in parents and pid not in found:
            found.append(pid)
            pid = parents[pid]
        return found

    known = [os.getpid(), *roles]
    above = {pid for one in known for pid in line(one)}
    under = os.path.normcase(os.path.join(os.path.realpath(_environment()), ""))
    return [f"{path} (process {pid})" for pid, _, path in listed
            if path and os.path.normcase(os.path.realpath(path)).startswith(under)
            and pid not in above and not set(known) & set(line(pid))]


# -- the journal -----------------------------------------------------------------------------

def journal_file(dirs: paths.Dirs) -> Path:
    return dirs.state / "update.json"


def read_journal(dirs: paths.Dirs) -> dict | None:
    """The journal of an update that has not come to its end. None where there is none, and for a
    file that holds something else.

    `ends` names the roles that the update still has to start again, each with the moment at which
    it was ended, in seconds since 1970, or with None while it was not. `jobos` and `roles` are
    what was found when the update began. The JobOS that reads the journal is another one than the
    JobOS that wrote it, so what is not known here is left as it is."""
    found = files.read_json(journal_file(dirs))
    if not isinstance(found, dict) or not isinstance(found.get("ends"), dict):
        return None
    found["ends"] = {role: at for role, at in found["ends"].items() if role in autostart.ROLES
                     and (at is None or isinstance(at, (int, float)))}
    return found


def _write_journal(dirs: paths.Dirs, journal: dict) -> None:
    files.write_json(journal_file(dirs), journal, private=True)


def _begin(dirs: paths.Dirs, found: Found) -> dict:
    """Write the journal of an update that begins now, and return it. A role that an earlier one
    ended and did not start again is this one's to start."""
    journal = {"jobos": found.installed,
               "roles": {role: state._asdict() for role, state in found.roles.items()},
               "ends": {role: state.ended for role, state in found.roles.items()
                        if state.by_entry or state.ended is not None}}
    _write_journal(dirs, journal)
    return journal


# -- what is said ----------------------------------------------------------------------------

def _joined(words: list[str]) -> str:
    """`a`, `a and b` or `a, b and c`."""
    return " and ".join(filter(None, [", ".join(words[:-1]), *words[-1:]]))


def _plan(found: Found) -> str:
    """What is installed, which roles the update will end and start again, and which it leaves and
    why."""
    said = [f"JobOS {found.installed} is installed."]
    restarted = [role for role in autostart.ROLES if found.roles[role].by_entry]
    if len(restarted) == 2:
        said.append("The server and the recorder run and were started by their entries; both are "
                    "started again after the update, and the recorder stops for a moment.")
    elif restarted:
        said.append(f"The {_NOUN[restarted[0]]} runs and was started by its entry; it is started "
                    "again after the update" + (", and stops for a moment."
                                                if restarted == ["client"] else "."))
    for role, state in found.roles.items():
        noun = _NOUN[role]
        if state.runs and not state.by_entry:
            said.append(f"The {noun} runs and was started by hand, so it is left running: it goes "
                        "on with the JobOS that it was started from until you start it again.")
        elif state.ended is not None:
            said.append(f"The {noun} was ended by an update that did not come to its end; it is "
                        "started again after this one.")
        elif state.entry and not state.runs:
            said.append(f"The {noun} does not run, and the update does not start it.")
    if len(said) == 1:
        said.append("Neither the server nor the recorder runs, and the update starts neither.")
    return " ".join(said)


def _hindrance(found: Found) -> str | None:
    """Why the update cannot go on, and what to do; None where it can."""
    if found.uv is None:
        return ("`uv`, with which JobOS is brought up to date, was not found: neither on the PATH "
                "nor where its installer puts it. The install line installs it, and brings JobOS "
                f"up to date as well:\n    {_install_line()}\n{BY_OTHER_MEANS}")
    if not found.of_uv:
        return (f"this JobOS was not installed with uv, whose receipt is not in {_environment()}. "
                "Bring it up to date in the way in which it was installed. Nothing was changed. "
                f"{BY_OTHER_MEANS}")
    if autostart._system() != "win32":
        return None
    by_hand = [role for role, state in found.roles.items() if state.runs and not state.by_entry]
    if not by_hand and not found.others:
        return None
    what = [f"the {_NOUN[role]}, which was started by hand" for role in by_hand] + found.others
    steps = [f"`jobos {role} stop` ends the {_NOUN[role]}." for role in by_hand]
    if found.others:
        steps.append("Close every AI agent that was given `jobos mcp`: it keeps a program of JobOS "
                     "running for as long as it is open. End every other `jobos` command too.")
    return ("Windows cannot replace a program that runs, and from the directory of JobOS runs: "
            f"{'; '.join(what)}. Nothing was changed. {' '.join(steps)} Then run `jobos update` "
            f"again. {BY_OTHER_MEANS}")


def _install_line() -> str:
    return INSTALL_LINES.get(autostart._system(), INSTALL_LINES[""])


# -- the command -----------------------------------------------------------------------------

def _command(args: argparse.Namespace) -> int:
    dirs = paths.dirs()
    found = look(dirs)
    hindrance = _hindrance(found)
    if hindrance:
        print(f"jobos: {hindrance}", file=sys.stderr)
        return 1
    print(_plan(found), flush=True)
    _begin(paths.prepare(dirs), found)
    return 0
