"""`jobos update`: make the installed JobOS the newest, and bring what runs or was copied from it in
line with what is installed.

An update replaces the files of the package and nothing else. A server and a recorder that run go
on with the code that they loaded, and what was made from an older JobOS stays as it was made. So
the command first looks how JobOS stands on this computer, and says what it found and which roles
it will end and start again.

It ends and starts what an entry for the login started, and nothing else (`jobos.autostart`). A
role that a person started by hand is theirs: it has their terminal, and only they can start it
there again. A role that does not run is not started. One that runs from the installed JobOS
already is left alone, so that an update that finds nothing new costs no recording.

JobOS's icon is a role like the two others where the system has one. It is started last, and an
icon that does not start is said and leaves nothing unfinished, because everything is recorded
without it. It is left alone as long as macOS waits for the person's answer about its notifications.

An account can have two JobOS, each with a Python of its own, and most often with one home. A role
whose entry starts the other one (`_other`) is that one's: it is neither ended nor started, and what
belongs to it stays as it is. With the server those are the records, which a server of an older
JobOS cannot read in a newer form, and the plugin of the agents, which talks to that server. With
the recorder it is the application of a Mac, about which macOS asks the person again after a build.
An entry of `jobos connect` in the settings of an AI agent is left in the same way.
Where an update has ended such a role all the same, it is started again as its entry has it.

What was found, and which roles the update ends, is written into a journal in the state directory
before anything is changed. An update that did not come to its end is gone on with from there.

Then uv is asked for the newest JobOS, and the installed one goes on in the place of the command
that ran, so that no step is done by a mix of two versions. For the same reason the older one reads
nothing of its package any more once uv has begun: whatever it still says it has loaded before.

`jobos update --finish` is the second half (`_Finish`): what runs, and what was made or copied from
an older JobOS, is brought in line with the one that is installed. It is also the command for after
an update by other means, such as the line that installs JobOS.

An older JobOS does not read the server's records once a newer one has brought them to its form.
With `--copy-records` they are copied before that and after the server has ended, and without the
copy they are not brought to another form (`_Finish.copy_records`).

Windows does not replace a program that runs. So there nothing may run from the directory of the
tool but this command and the roles that it will end, and where something does, the command names
it and changes nothing. The command itself is such a program too. It therefore opens a window in
which a PowerShell waits for its end, asks uv and starts the installed `jobos update --finish`
(`_in_a_window`). The roles are ended only once that window runs. `jobos words install` puts what
reads the words beside JobOS through the same window (`put_beside`). A command that begins while uv
is at work there does nothing (`jobos.update_window`).
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import hashlib
import itertools
import os
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Callable, Collection, Iterator, NamedTuple

from jobos import (about, app_control, autostart, connect, files, hermes, network, newer, paths,
                   programs, uninstall, update_window)
from jobos.client import cli as client_cli
from jobos.client import deletions, describe, pairing, screens_cli, told
from jobos.client.icon import NOT_THERE
from jobos.client.recorder import gnome_extension
from jobos.server import cli as server_cli
from jobos.server import deletion, engines, run, store

_NOUN = {"server": "server", "client": "recorder", "icon": "icon"}
"""What a person calls the program of each role."""

INSTALL_LINES = {
    "win32": "irm https://raw.githubusercontent.com/jobos-tech/jobos/main/install.ps1 | iex",
    "wget": "wget -nv -O- https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | sh",
    "": "curl -LsSf https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh | sh"}
"""The lines of the guide that install JobOS: on Windows, on another system that has `wget` and no
`curl`, and on every other."""

UPGRADE = ("tool", "upgrade", "jobos", "--reinstall-package", "jobos")
"""What uv is asked, in the words of the install scripts. It keeps the source, the Python and what
was installed beside JobOS. Every commit of JobOS carries one version of the package, so without the
last two words uv would take the installed JobOS for the newest."""

NEW_CONSOLE = 0x00000010
"""CREATE_NEW_CONSOLE: a program gets a window of its own."""

BEGIN_SECONDS = 60
"""How long the window has to run its first line. PowerShell takes some seconds to start, and more
on a slow computer that looks at every program first."""

LEFT_SECONDS = 60
"""How long the window waits for what still runs from the directory of the tool. A role that was
told to end has a minute for it."""

AGAIN_TIMES = 3
"""How often the window asks uv again at the most, where uv has failed and left JobOS damaged."""

AGAIN_SECONDS = 5
"""How long the window waits before each of these. What was in uv's way is mostly gone by then: a
command that a person typed, or a program that looks at every new file."""

VERSION = ("-P", "-m", "jobos", "--version")
"""What the Python of the tool is given to say which JobOS is installed."""

FINISH = ("-P", "-m", "jobos", "update", "--finish")
"""What the Python of the tool is given to go on as the installed JobOS. With -P, a clone of JobOS
in the directory in which the person works is not taken for the installed one. The home of a second
copy of JobOS goes on in JOBOS_HOME."""


def add_parser(commands: argparse._SubParsersAction) -> None:
    update = commands.add_parser(
        "update", help="bring JobOS up to date, with everything that runs or was copied from it",
        description="Bring JobOS up to date with uv, and start again from it what the entries for "
                    "the login had started. It says first what it will end and start.")
    update.add_argument("--finish", action="store_true",
                        help="bring what runs or was copied from JobOS in line with the installed "
                             "one, and fetch nothing: after an update by other means, or to go on "
                             "with an update that did not come to its end")
    update.add_argument("--copy-records", action="store_true",
                        help="copy the server's records before the installed JobOS opens them: a "
                             "newer one can bring them to a form that an older one cannot read")
    update.add_argument("--look", nargs="?", const=True, choices=("on", "off"),
                        help="update nothing, and say whether JobOS looks once a day for a newer "
                             "one and when it last did; `on` and `off` switch that")
    # What the install scripts ask of the JobOS that they have installed over another one.
    update.add_argument("--removed", action="store_true", help=argparse.SUPPRESS)
    update.set_defaults(run=_command, refuse=update.error)


class Role(NamedTuple):
    """How the server, the recorder or the icon stands on this computer."""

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

    other: str | None = None
    """The Python of another JobOS that the entry starts (`_other`). The role is that one's then."""

    asks: bool = False
    """Whether macOS still asks the person about the notifications of this role, the icon. The
    question goes with the program, and counts as a no from then on."""


class Found(NamedTuple):
    """What `look` found."""

    installed: str
    uv: list[str] | None
    of_uv: bool
    roles: dict[str, Role]
    others: list[str]

    @property
    def by_entry(self) -> list[str]:
        """The roles of this JobOS that run and that their entries started, and that can be ended
        now."""
        return [role for role, state in self.roles.items()
                if state.by_entry and not state.other and not state.asks]


def look(dirs: paths.Dirs) -> Found:
    """How JobOS stands on this computer: which one is installed, how uv is started, whether JobOS
    is a tool of uv's, how each role stands and, on Windows, which other programs run from the
    directory of the tool. Nothing is changed."""
    journal = read_journal(dirs)
    roles = {role: _role(dirs, role, (journal or {}).get("ends", {}).get(role))
             for role in autostart.roles()}
    others = (_others([state.pid for state in roles.values() if state.runs and not state.other])
              if autostart._system() == "win32" else [])
    return Found(about.version(), _uv(), (_environment() / "uv-receipt.toml").is_file(), roles,
                 others)


def _role(dirs: paths.Dirs, role: str, ended: float | None) -> Role:
    runs = autostart.runs(role)
    wrote = autostart.told(role) if runs else {}
    other = None
    try:
        way = autostart._way(role)
        entry = way.exists()
        # launchd keeps an agent loaded whose program has ended well. A role that runs then is one
        # that a person started since, so the way is asked for a process of its own as well.
        by_entry = runs and entry and way.active() and way.alive() is not False
        other = _other(way)
    except (autostart.Unsupported, OSError):
        entry = by_entry = False
    return Role(runs, wrote.get("jobos"), entry, by_entry, wrote.get("pid"),
                None if runs else ended, other, wrote.get("notifications") == "asked")


def _other(way) -> str | None:
    """The Python of another JobOS that an entry for the login starts, as the entry names it. None
    where there is no entry and where it is not another one's (`of_another`)."""
    words = (uninstall._words_of_windows(way.value() or "") if isinstance(way, autostart._RunKey)
             else uninstall._words_of_file(way.path))
    if uninstall._role_of(words) is None:
        return None     # not as JobOS writes it, so its program can be anything
    theirs, mine = (next(filter(uninstall._is_python, line), "") for line in (words, way.words()))
    return of_another(theirs, mine)


def of_another(theirs: str, mine: str) -> str | None:
    """The Python `theirs`, which an entry starts, where it has another JobOS than the one of the
    Python `mine`. None where both have one JobOS, and where the entry is nobody's: its Python is
    gone or has no JobOS, as after JobOS was installed anew in another place. Such an entry is
    written anew.

    uv makes the Pythons of its tools links to one file, and each has the packages of the directory
    that its link lies in. So two paths name one Python where that directory is one as well as the
    file. The directory can be written in two ways, and it has the names `python` and `python3`."""
    one, other = Path(theirs), Path(mine)
    if (not theirs or paths.is_one_place(one.parent, other.parent)
            and paths.is_one_place(one, other)):
        return None
    return theirs if _has_jobos(theirs) else None


def _has_jobos(python: str) -> bool:
    """Whether this Python is there and has a JobOS of its own that starts. It is asked itself,
    because only it knows where it finds packages, and without the variables of this terminal, which
    the start at login does not have. One that does not answer in time is there."""
    try:
        return subprocess.run([python, "-E", *VERSION], stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=60).returncode == 0
    except subprocess.TimeoutExpired:
        return True
    except OSError:
        return False


def program(name: str, path: str | None = None) -> list[str] | None:
    """A program that this command runs, as the start of a command; None where there is none on
    the `PATH`, or in the directories of `path` where they are given."""
    found = programs.which(name, path)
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


def _line(parents: dict[int, int], pid: int | None) -> list[int]:
    """The process and those that it descends from. Windows gives a number out again, so the line
    can come back to a process that is in it."""
    found: list[int] = []
    while pid in parents and pid not in found:
        found.append(pid)
        pid = parents[pid]
    return found


def _of_the_tool(path: str | None) -> bool:
    """Whether the program at `path` lies in the directory of the tool."""
    under = os.path.normcase(os.path.join(os.path.realpath(_environment()), ""))
    return bool(path) and os.path.normcase(os.path.realpath(path)).startswith(under)


def _others(roles: list[int | None]) -> list[str]:
    """The programs that run from the directory of the tool and belong neither to this command nor
    to a role that runs, whose processes are `roles`, each with its path and its number.

    The Python of a tool is a small program there that starts the real one, which lies elsewhere
    and is the process that a role writes down. So a role has what it started, and the programs of
    the directory right above it. What stands above those is not its own: that can be a setup which
    has started the role and is still at work. This command has all that it descends from, because
    that waits for its end."""
    listed = _programs()
    parents = {pid: parent for pid, parent, _ in listed}
    program_of = {pid: path for pid, _, path in listed}
    known = [os.getpid(), *roles]
    above = set(_line(parents, os.getpid()))
    for role in roles:
        above.update(itertools.takewhile(lambda pid: _of_the_tool(program_of[pid]),
                                         _line(parents, role)[1:]))
    return [f"{path} (process {pid})" for pid, _, path in listed if _of_the_tool(path)
            and pid not in above and not set(known) & set(_line(parents, pid))]


def _own_line() -> list[int]:
    """This process and the programs of JobOS above it, which wait for its end and end after it: the
    Python of the tool, and the `jobos.exe` that uv has put among its commands."""
    listed = _programs()
    program_of = {pid: path for pid, _, path in listed}
    own = [os.getpid()]
    for pid in _line({pid: parent for pid, parent, _ in listed}, os.getpid())[1:]:
        path = program_of[pid]
        if not _of_the_tool(path) and os.path.basename(path or "").lower() != "jobos.exe":
            break
        own.append(pid)
    return own


# -- the journal -----------------------------------------------------------------------------

def journal_file(dirs: paths.Dirs) -> Path:
    return dirs.state / "update.json"


def read_journal(dirs: paths.Dirs) -> dict | None:
    """The journal of an update that has not come to its end. None where there is none, and for a
    file that holds something else.

    `ends` names the roles that the update still has to start again, each with the moment at which
    it was ended, in seconds since 1970, or with None while it was not. `copy_records` says that
    the server's records are still to be copied. `jobos`, `command` and `roles` are what was found
    when the update began. The JobOS that reads the journal is another one than the JobOS that wrote
    it, so what is not known here is left as it is."""
    found = files.read_json(journal_file(dirs))
    if not isinstance(found, dict) or not isinstance(found.get("ends"), dict):
        return None
    found["ends"] = {role: at for role, at in found["ends"].items() if role in autostart.roles()
                     and (at is None or isinstance(at, (int, float)))}
    return found


def _write_journal(dirs: paths.Dirs, journal: dict) -> None:
    files.write_json(journal_file(dirs), journal, private=True)


def _begin(dirs: paths.Dirs, found: Found, ends: list[str], jobos: str | None = None,
           copy: bool = False, command: int | None = None) -> dict:
    """Write the journal of an update that ends the roles `ends`, and return it. A role that an
    earlier update ended and did not start again is this one's to start. `jobos` is the JobOS before
    the update, where that is not the one that was found, `copy` whether the records are to be
    copied, and `command` when `jobos.exe` was written, before uv is asked (`app_control`)."""
    journal = {"jobos": jobos or found.installed, "command": command, "copy_records": copy,
               "roles": {role: state._asdict() for role, state in found.roles.items()},
               "ends": {role: state.ended for role, state in found.roles.items()
                        if role in ends or state.ended is not None}}
    _write_journal(dirs, journal)
    return journal


# -- what is said ----------------------------------------------------------------------------

def _refused(error: OSError) -> str:
    """What the system refused, by the path as it is written and in the system's own words. Not
    every error names a path. A full disk is called that, whatever file it was."""
    if error.errno == errno.ENOSPC:
        return "the disk is full"
    return paths.refused(error) or error.strerror or str(error)


_KEPT = ("jobos: nothing is recorded: the recorder runs, and macOS does not let it record the "
         "screen. ")

ANSWER_MACOS = (
    f"{_KEPT}Somebody at the Mac has to answer macOS's questions about JobOS: {{}}. The recording "
    "begins by itself a few seconds after the last answer. Where it does not, run `jobos client "
    "allow` at the Mac: macOS asks again then, or the list opens, as after a Deny.")
ASK_MACOS = (
    f"{_KEPT}{client_cli.MACOS_GOES_ON.format(client_cli.ALLOW)} The recording begins by itself a "
    "few seconds later.")
"""The last words where macOS keeps the recorder from the screen, for whoever reads them, who can be
an agent away from the Mac: where this command has just had macOS ask and waits for nobody, and
where it has not asked or has waited. In the second case no question and no list need stand on the
screen, so the first step there is the command that brings them."""


def _joined(words: list[str]) -> str:
    """`a`, `a and b` or `a, b and c`."""
    return " and ".join(filter(None, [", ".join(words[:-1]), *words[-1:]]))


def _again(roles: list[str], when: str) -> str:
    """That these roles will be ended and started again, one of them or several."""
    if len(roles) > 1:
        who = autostart._capital(_joined([f"the {_NOUN[role]}" for role in roles]))
        return (f"{who} run and were started by their entries; "
                f"{'both' if len(roles) == 2 else 'all'} are started again {when}"
                + (", and the recorder stops for a moment." if "client" in roles else "."))
    return (f"The {_NOUN[roles[0]]} runs and was started by its entry; it is started again {when}"
            + (", and stops for a moment." if roles == ["client"] else "."))


def _left(role: str, python: str) -> str:
    """That the update leaves a role to the JobOS of this Python, with what belongs to the role."""
    what = ("the server, its records and the plugin of the Hermes agents as they are"
            if role == "server" else
            "the recorder and the application JobOS as they are"
            if role == "client" and autostart._system() == "darwin" else
            f"the {_NOUN[role]} as it is")
    return (f"The entry for the {_NOUN[role]} starts another JobOS, that of {python}, so the "
            f"update leaves {what}.")


def _plan(found: Found) -> str:
    """What is installed, which roles the update will end and start again, and which it leaves and
    why."""
    said = [f"JobOS {found.installed} is installed."]
    if found.by_entry:
        said.append(_again(found.by_entry, "after the update"))
    for role, state in found.roles.items():
        noun = _NOUN[role]
        if state.other:
            said.append(_left(role, state.other))
        elif state.runs and not state.by_entry:
            said.append(f"The {noun} runs and was started by hand, so it is left running: it goes "
                        "on with the JobOS that it was started from until you start it again.")
        if state.ended is not None:
            said.append(f"The {noun} was ended by an update that did not come to its end; it is "
                        "started again after this one.")
        elif state.entry and not state.runs and not state.other:
            said.append(f"The {noun} does not run, and the update does not start it.")
    if len(said) == 1:
        said.append("Neither the server nor the recorder runs, and the update starts neither.")
    return " ".join(said)


# -- what does not run at the end ------------------------------------------------------------

_MEANS = {"server": "no recording reaches it", "client": "nothing is recorded"}
"""What it means for the person that a role does not run."""


def _start_line(dirs: paths.Dirs, role: str) -> str | None:
    """The line with which a person starts `role` on this computer. None where nothing tells that it
    is to run here. A role that starts at login is, and so are the recorder of a computer that is
    paired and the server that such a computer has of its own. Those two are started by hand where
    no entry does it. None as well for a role of another JobOS, which the line would take over."""
    if _role(dirs, role, None).other:
        return None
    if _starts_at_login(role):
        return f"jobos {role} autostart on"
    known = pairing.load(dirs)
    here = known is not None and (role == "client" or run.reaches_only_this_computer(known.server))
    return f"jobos {role} run" if here else None


def _runs(role: str) -> bool | None:
    """Whether the role runs now; None where that cannot be told."""
    try:
        return autostart.runs(role)
    except OSError:
        return None


def _idle(dirs: paths.Dirs, spoken: Collection[str] = ()) -> list[str]:
    """The last words of the command, wherever it ends: of each role that is to run on this computer
    and does not, a sentence with the one line that starts it. A person who has paused the recording
    is told that it is paused, and nothing of the recorder. `spoken` are the roles of which the
    caller has said already how they are started."""
    said, paused = [], pairing.whose_pause(dirs)
    for role in autostart.ROLES:
        if role == "client" and paused is not None and not deletions.pauses(paused):
            said.append(describe.PAUSED)
        elif role not in spoken and _runs(role) is False and (line := _start_line(dirs, role)):
            said.append(f"The {_NOUN[role]} does not run, and {_MEANS[role]} until it does. "
                        f"`{line}` starts it.")
    return said


def _again_with(copy: bool) -> str:
    """The command that a person runs again, with what they had asked it for."""
    return "`jobos update --copy-records`" if copy else "`jobos update`"


def _by_other_means(copy: bool) -> str:
    """What is left to do after an update that this command did not make. `copy` is whether the
    person has asked for a copy of the records."""
    return ("After an update by other means, `jobos update --finish` brings everything that runs "
            "or was copied from JobOS in line with it."
            + (" With `--copy-records` it copies the server's records first." if copy else ""))


def _hindrance(found: Found, copy: bool) -> str | None:
    """Why the update cannot go on, and what to do; None where it can."""
    if found.uv is None:
        return ("`uv`, with which JobOS is brought up to date, was not found: neither on the PATH "
                "nor where its installer puts it. " + _with_install_line(
                    "The install line installs it, and brings JobOS up to date as well:",
                    "install it, one after the other in PowerShell, and bring JobOS up to date as "
                    "well:") + f"\n{_by_other_means(copy)}")
    if not found.of_uv and about.in_uvs_place(_environment()):
        return ("uv has lost its receipt of this JobOS, and upgrades nothing without one. Nothing "
                "was changed. " + _with_install_line(
                    "The install line installs JobOS anew:",
                    "install JobOS anew, one after the other in PowerShell:")
                + f"\n{_by_other_means(copy)}")
    if not found.of_uv:
        return (f"this JobOS was not installed with uv, whose receipt is not in {_environment()}. "
                "Bring it up to date in the way in which it was installed. Nothing was changed. "
                f"{_by_other_means(copy)}")
    return _in_the_way(found, _again_with(copy))


def _in_the_way(found: Found, again: str) -> str | None:
    """What runs from the directory of the tool on Windows and is not this command's to end, with
    how a person ends it and what they run `again` then. None where nothing does."""
    if autostart._system() != "win32":
        return None
    by_hand = [role for role, state in found.roles.items()
               if state.runs and not state.by_entry and not state.other]
    if not by_hand and not found.others:
        return None
    what = [f"the {_NOUN[role]}, which was started by hand" for role in by_hand] + found.others
    steps = ["Ctrl-C in its terminal ends the icon." if role == "icon" else
             f"`jobos {role} stop` ends the {_NOUN[role]}." for role in by_hand]
    # Not before the window is through: a program that runs again would be in its way.
    starts = [f"`jobos {autostart._WORDS[role]} run` starts the {_NOUN[role]} again"
              for role in by_hand]
    if found.others:
        steps.append("Close every AI agent that was given `jobos mcp`: it keeps a program of JobOS "
                     "running for as long as it is open. Let a setup that is still at work come "
                     "to its end, and end every other `jobos` command too.")
        starts.append("the agents can be opened again")
    return ("Windows cannot replace a program that runs, and from the directory of JobOS runs: "
            f"{'; '.join(what)}. Nothing was changed. {' '.join(steps)} Then run "
            f"{again} again. Once its window asks for Enter, {_joined(starts)}.")


def _install_line(source: str | None = None) -> str:
    """The line that installs JobOS on this computer, where uv keeps this one. With `source` it
    installs what is there, over the JobOS that is installed, and whatever that one was installed
    from. What the script has to be told stands before the shell that runs it, behind the pipe. On
    Windows it stands in lines of its own, one for each variable: a line with all of it is longer
    than a terminal is wide, and a triple click there takes the row of it that it was made on."""
    if autostart._system() == "win32":
        told = about.named_places() | ({"JOBOS_SOURCE": source} if source else {})
        return "\n".join([*about.powershell_lines(told), INSTALL_LINES["win32"]])
    line = INSTALL_LINES["wget" if not shutil.which("curl") and shutil.which("wget") else ""]
    told = (f"JOBOS_SOURCE={source} " if source else "") + about.line_start()
    return line.replace("| sh", f"| {told}sh")


def _with_install_line(one: str, several: str, source: str | None = None) -> str:
    """The install line (`_install_line`), set in below the words that lead to it: `one` where it is
    a single line, and `several` behind the number of its lines where Windows needs more."""
    lines = _install_line(source).split("\n")
    if len(lines) > 1:
        one = f"These {('two', 'three', 'four')[len(lines) - 2]} lines {several}"
    return "\n    ".join([one, *lines])


def _fixed_commit() -> str | None:
    """The commit from which JobOS was installed, where that was asked for: uv upgrades it from
    there, so nothing newer ever comes. None for a source that goes on, as a branch does."""
    source = about.origin()
    git = source.get("vcs_info")
    asked = (str(git.get("requested_revision")) if isinstance(git, dict) else
             str(source.get("url")).rpartition("/archive/")[2].removesuffix(".tar.gz"))
    return asked if re.fullmatch("[0-9a-f]{7,40}", asked) else None


def _stays_at(commit: str) -> str:
    """That this JobOS stays at `commit`, and what brings the newest one again. On Windows this
    stands in the window of an update, which Enter closes, so what shows it once more is named."""
    from jobos.server import engines

    return (f"This JobOS was installed from one fixed commit, {commit[:7]}, and stays at it: "
            "`jobos update` finds nothing newer. " + _with_install_line(
                "This line brings the newest one again:",
                "bring the newest one again, one after the other in PowerShell, and `jobos update "
                "--finish` shows them once more:", engines.REPOSITORY))


# -- the second half -------------------------------------------------------------------------

def _now() -> float:
    return time.time()


def _is(jobos: str | None, installed: str) -> bool:
    """Whether `jobos` is known to be the installed one. A version that names no commit is that of
    every state of a directory or of a clone, so it does not tell."""
    return jobos == installed and installed.endswith(")")


def _recorder_last(roles: list[str]) -> list[str]:
    """These roles in the order in which they are ended. From the end of the recorder on nothing is
    recorded, so nothing else is waited for after it."""
    return sorted(roles, key=lambda role: role == "client")


def _end(way) -> None:
    """Have the system that started a role by its entry end it, and leave the entry as it is."""
    if isinstance(way, autostart._Systemd):
        autostart._do("systemctl", "--user", "stop", way.unit)
    elif isinstance(way, autostart._Launchd):
        way.unload()
    else:
        way.stop()


def _longest(role: str) -> int:
    """For how many seconds at the most the end of a role is waited for."""
    return autostart.longest_stop(role) + autostart.STARTED_SECONDS


def _say(line: str) -> None:
    print(line, flush=True)


def _start(way, others: bool = False) -> None:
    """Have an entry that is there start its role. One that is switched off stays so, and one of
    another JobOS, as `others` says, stays as that one has written it."""
    if isinstance(way, autostart._Systemd):
        # `install` would enable the unit as well. Why `restart` and not `start` is said there.
        autostart._do("systemctl", "--user", "restart", way.unit)
    elif not others:
        way.install(start=True, active=False)
    elif isinstance(way, autostart._Launchd):
        autostart._do("launchctl", "bootstrap", way.domain, str(way.path))
    else:
        way.process = autostart._detached(uninstall._words_of_windows(way.value()))


def _started(role: str, others: bool = False) -> bool:
    """Have the entry of a role start it. Returns whether the role has come up; False says that it
    is slower than that. Raises `autostart.Failed` where it cannot start, or has ended again. The
    settings are read first as this JobOS reads them, which tells nothing of the `others`."""
    way = autostart._way(role)
    refused = None if others else autostart._refusal(role)
    if refused:
        raise autostart.Failed(refused)
    _start(way, others)
    if autostart._came_up(role):
        return True
    if way.alive() is False:
        raise autostart.Failed(f"it ended right after its start. {way.printed()}")
    return False


def _starts_at_login(role: str) -> bool:
    """Whether the entry of a role is there and switched on."""
    return (autostart.status(role)["installed"]
            and not autostart._switched_off(autostart._way(role)))


def _gone(role: str) -> bool:
    """Whether the role that was told to end has ended, looked for as long as `autostart` looks
    for one that it has started."""
    deadline = time.monotonic() + autostart.STARTED_SECONDS
    while autostart.runs(role):
        if time.monotonic() >= deadline:
            return False
        time.sleep(autostart.POLL_SECONDS)
    return True


def _form(path: Path, how: str = "mode=ro") -> int | None:
    """The number of the form that the server's records at `path` have. None where they do not tell
    it: what is wrong with them is said by `store.Store`, which opens them next. `how` is what
    SQLite is told of the file."""
    try:
        with contextlib.closing(sqlite3.connect(f"{path.as_uri()}?{how}", uri=True)) as records:
            return int(records.execute("SELECT value FROM meta WHERE key = 'schema'").fetchone()[0])
    except (sqlite3.Error, TypeError, ValueError):
        return None


def _readable_copy(records: Path) -> Path | None:
    """The newest copy beside the server's records that this JobOS can read; None without one. A
    copy is opened as a file that nobody changes. SQLite otherwise leaves two files of its own
    beside it, which `jobos server delete` would name as copies."""
    readable = [copy for copy in map(Path, deletion.copies(records))
                if 1 <= (_form(copy, "immutable=1") or 0) <= store.SCHEMA]
    return max(readable, key=lambda copy: copy.stat().st_mtime, default=None)


def _unused(path: Path) -> Path:
    """`path`, or where a file has that name the first of `path-2`, `path-3` and so on that none
    has."""
    found, number = path, 1
    while found.exists():
        number += 1
        found = path.with_name(f"{path.name}-{number}")
    return found


def _copy(records: Path, target: Path) -> None:
    """Copy the server's records to `target`, which is there only once the copy is whole. SQLite
    makes it, with what stands in its log, from a reader that cannot write to the records."""
    part = target.with_name(f"{target.name}.tmp")
    files.remove(part)
    try:
        part.touch(mode=0o600)      # nobody else reads it while it has not the records' rights
        with contextlib.closing(sqlite3.connect(f"{records.as_uri()}?mode=ro", uri=True)) as held, \
                contextlib.closing(sqlite3.connect(part)) as copy:
            held.backup(copy)
        shutil.copymode(records, part)
        files.patiently(os.replace, part, target)
    except BaseException:
        with contextlib.suppress(OSError):
            files.remove(part)
        raise


def _helper() -> Path | None:
    """The program of the helper application through which the recorder of this Mac works. None on
    another system, where there is no application, and for one that `jobos client helper build`
    does not make."""
    if autostart._system() != "darwin":
        return None
    from jobos.client.recorder import macos

    found = autostart._Launchd("client").helper()
    app = macos.bundle(found)
    return Path(found) if app and app.name == macos.BUNDLE and os.path.exists(found) else None


def _can_build() -> bool:
    """Whether Apple's tools for a build of the helper application are on this Mac. No recording is
    ended for a build that cannot be made."""
    from jobos.client.recorder import macos_build

    return macos_build._has_tools()


def _built(program: Path) -> dict:
    """What is noted of an application that was built: which build it is, and from which sources
    it was made, those of the JobOS that runs."""
    from jobos.client.recorder import macos_build

    sources = b"".join(macos_build.source(name).read_bytes() for name in macos_build.SOURCES)
    return {"program": hashlib.sha256(program.read_bytes()).hexdigest(),
            "sources": hashlib.sha256(sources).hexdigest()}


def _unlisted(dirs: paths.Dirs, known: list[dict]) -> dict | None:
    """The agent that `hermes` uses when none is named, where it was given this JobOS before there
    was a list of agents. Its settings say whose it is: another program can have a plugin of the
    same name."""
    command = hermes.program()
    if command is None or any(agent["profile"] is None for agent in known):
        return None
    asked = hermes.Hermes(command)
    try:
        home = asked.home()
        if (any(hermes._same(agent["home"], home) for agent in known)
                or not (home / "plugins" / hermes.PLUGIN / "plugin.yaml").is_file()):
            return None
        told = asked.setting(f"{hermes.ENTRY}.settings")
    except hermes.HermesFailed:
        return None
    own = hermes.own_files(dirs)["token_file"]
    if not isinstance(told, dict) or not hermes._is_own(told.get("token_file"), own):
        return None
    return {"home": str(home), "profile": None, "job": ""}


class _Finish:
    """The second half of an update, done by the JobOS that is installed.

    Every step can be repeated. One that fails is said, and those after it are taken all the same,
    because each role that was ended has to run again. The server alone waits for other steps: it
    is not started where its records could not be opened, or could not be copied before that. The
    journal stays while something failed, and names what is still to be done.
    """

    def __init__(self, dirs: paths.Dirs, found: Found | None = None) -> None:
        self.dirs, self.found = dirs, found or look(dirs)
        self.journal: dict = {}
        self.whole = True
        """Whether nothing has failed so far."""
        self.questions: list[dict] = []
        """The settings that name an application which macOS has to be asked about, as a build
        leaves them (`macos_build.build`): the roles run again before that is done."""
        self.allowed: dict = {}
        """What macOS allows the application (`macos.allowed`), as it was last asked."""
        self.same: list[str] = []
        """What was found to be of the installed JobOS already."""
        self.several = screens_cli.were_recorded(dirs)
        """Whether a recorder from before this step recorded several screens."""
        self.helper = None if self.found.roles["client"].other else _helper()
        self.helper_note = dirs.state / "helper.json"
        self.helper_is_older = self.helper is not None and (
            files.read_json(self.helper_note) != _built(self.helper))
        """Whether the Mac's helper application is not noted to be made from this JobOS."""
        self.can_build = self.helper_is_older and _can_build()
        self.newer: int | None = None
        """The form of the server's records, where that is a newer JobOS's and this one cannot open
        them."""

    def run(self, copy: bool) -> int:
        """Take every step, and return the status of the command. The records are copied where
        `copy` or the journal says so."""
        earlier, installed = read_journal(self.dirs), self.found.installed
        # Without a journal, or in that of an older JobOS, nothing says that uv has written it.
        written = app_control.written()
        had = (earlier or {}).get("command", written)
        if earlier is None:
            print(f"JobOS {installed} is installed.")
        elif _is(earlier.get("jobos"), installed):
            # It was the newest, or uv did not get so far, as in the window on Windows.
            print(f"Installed as before: JobOS {installed}.")
        else:
            # Beside the older one: uv can have ended with `Nothing to upgrade` right before this,
            # because every commit carries one version of the package.
            before = earlier.get("jobos")
            print(f"Installed: JobOS {installed}"
                  + ("" if before in (None, installed) else f", in the place of {before}") + ".")
        ends = [role for role in self.found.by_entry if self.is_behind(role)]
        if ends and earlier is None:
            print(_again(ends, "now"))
        builds = self.builds()
        sys.stdout.flush()
        try:
            self.journal = _begin(self.dirs, self.found, ends, (earlier or {}).get("jobos"),
                                  copy or bool((earlier or {}).get("copy_records")), had)
        except OSError as error:
            return _not_begun(self.dirs, error, "`jobos update --finish`")
        if written not in (None, had):
            with self.trying("the command `jobos` could not be made one that Windows runs"):
                app_control.renewed()
        if builds:
            # Behind the journal: a disk without room for that has none for the certificate either.
            self.announce_build()
            sys.stdout.flush()
        # The recorder does this at its start as well, and says nothing of it.
        changed = not self.found.roles["client"].other and gnome_extension.refresh()
        for role in _recorder_last(ends):
            self.end(role)
        # The records and the plugin of the agents go with the server, whosever it is.
        has_server = not self.found.roles["server"].other
        withheld = (self.copy_records() or self.open_records()) if has_server else None
        ended = [role for role, at in self.journal["ends"].items() if at is not None]
        gaps: dict[str, float | None] = {}
        if builds:
            # The build takes up to a minute, and the server does not wait for it: a recorder of
            # another computer delivers to it meanwhile.
            self.write_entry("server")
            gaps["server"] = self.start("server", withheld)
            self.build_helper()
            self.write_entry("client")
            gaps["client"] = self.start("client", None)
        else:
            self.build_helper()
            for role in autostart.ROLES:
                self.write_entry(role)
            # The recorder first: nothing is recorded until it runs.
            for role in reversed(autostart.ROLES):
                gaps[role] = self.start(role, withheld if role == "server" else None)
        if "icon" in self.found.roles:
            gaps["icon"] = self.start_icon()
        refused = not self.questions and self.is_refused()
        self.say_roles(gaps, refused or bool(self.questions))
        self.say_others()
        if has_server:
            self.refresh_agents()
        self.refresh_entries()
        # A build has the recorder started again, so it is in no list of what is up to date.
        if refused:
            self.same = [what for what in self.same if what != f"the {_NOUN['client']}"]
        if self.same:
            print(f"Up to date already: {_joined(self.same)}.")
        # Of records that a newer JobOS wrote `close` says what is to be done, with the same line.
        fixed = None if self.newer else _fixed_commit()
        if fixed:
            print(_stays_at(fixed))
        if self.whole:
            self.tell_of_the_icon()
        self.tell_what_is_recorded(not (refused or self.questions))
        if has_server and withheld is None:
            # It opens the records. Those that could not be copied stay in their older form.
            self.tell_of_lost_words()
        # Of a role that was ended and has not come up, `start` has said what is to be done.
        spoken = [role for role in ended if gaps[role] is None] + ["server"] * bool(self.newer)
        for line in _idle(self.dirs, spoken):
            print(line)
        if changed:
            # One that gives no answer is in use too: a newer GNOME does not run the older one.
            with contextlib.suppress(OSError):
                if gnome_extension.state() in ("runs", "fails"):
                    print(gnome_extension.CHANGED)
        status = self.close()
        # Last of all: whatever ends the command while it waits for the person finds both roles
        # running and every other step taken.
        asked = False
        if self.questions:
            lets = self.has_macos_ask()
            asked, refused = lets is not None, not lets
            if lets:
                self.tell_what_is_recorded()        # what was left out above
        if refused:
            sys.stdout.flush()
            print((client_cli.MACOS_REFUSES.format(client_cli.ALLOW)
                   if not autostart.runs("client") else
                   ANSWER_MACOS.format(client_cli._open_questions(self.allowed))
                   if asked and not client_cli._at_a_terminal() else ASK_MACOS)
                  + client_cli._no_restart(self.allowed), file=sys.stderr, flush=True)
            return 1
        # Somebody whose output goes into a file would not see what the command waits for.
        if status == 0 and client_cli._at_a_terminal() and sys.stdout.isatty():
            newer.ask(self.dirs)
        return status

    def close(self) -> int:
        """Forget the journal, or say that the update is not finished. Returns the status of the
        command."""
        if self.whole:
            files.remove(journal_file(self.dirs))
            return 0
        # On a disk that is full the journal stays as it is. It names every role that was ended, and
        # one that runs again by now is passed over.
        with contextlib.suppress(OSError):
            _write_journal(self.dirs, self.journal)
        self.fails("the update is not finished" + (
            f": {self.ways_on()}" if self.newer else
            ". Once that is put right, `jobos update --finish` goes on from here."))
        return 1

    def ways_on(self) -> str:
        """What is wrong with records that a newer JobOS wrote, and what leads on from there."""
        from jobos.server import engines

        path = run.store_path(self.dirs)
        copy, newest = _readable_copy(path), _with_install_line(
            "This line does that:", "do that, one after the other in PowerShell:",
            engines.REPOSITORY)
        said = (f"the server's records in {path} have the form of a newer JobOS, schema "
                f"{self.newer}, and this one reads up to {store.SCHEMA}, so no server of this "
                "JobOS runs on them. ")
        if copy is None:
            return (f"{said}No copy that this JobOS reads is beside them, so the way on is to "
                    f"install the newest JobOS. {newest}")
        # A copy that is written over the file of a server that runs damages both.
        ends = "" if _runs("server") is False else "end the server with `jobos server stop`, "
        return (f"{said}There are two ways on. To stay with this JobOS, put back the copy of them "
                f"that it reads: {ends}delete {path.name}-wal and {path.name}-shm where they are "
                f"there, copy {copy} over {path.name}, and run `jobos update --finish`. What came "
                "after that copy is not in it. To keep everything, install the newest JobOS. "
                f"{newest}")

    def is_behind(self, role: str) -> bool:
        """Whether a role has to be started again: it is not known to run from the installed
        JobOS, or it works through the application that is built again, as the recorder does and
        the icon."""
        return (not _is(self.found.roles[role].jobos, self.found.installed)
                or role != "server" and self.builds())

    def builds(self) -> bool:
        """Whether the helper application is built again now. It is not replaced under a recorder
        that a person started."""
        recorder = self.found.roles["client"]
        return self.can_build and (recorder.by_entry or not recorder.runs)

    def fails(self, said: str) -> None:
        self.whole = False
        sys.stdout.flush()
        print(f"jobos: {said}", file=sys.stderr, flush=True)

    @contextlib.contextmanager
    def trying(self, what: str, role: str | None = None):
        """Take a step. Where it fails, say what could not be done and why, and go on. Of a `role`
        that was to be started, say as well when its entry starts it."""
        try:
            yield
        except (autostart.Failed, autostart.Unsupported, store.StoreError, connect.NotDone,
                OSError) as error:
            why = _refused(error) if isinstance(error, OSError) else error
            later = role and _starts_at_login(role)
            self.fails(f"{what}: {str(why).rstrip('.')}."
                       + (" Its entry tries again at the next login." if later else ""))

    # The steps, in their order.

    def announce_build(self) -> None:
        """Say that macOS may ask about the application that is built again, so that the person
        stays at the Mac. Nothing is said where one certificate signs this build and the one before,
        because macOS then asks nothing. Where the application gets the certificate of this Mac now,
        it is the last time that an update needs the person."""
        from jobos.client.recorder import macos, macos_build

        certificate, _ = macos_build.certificate()
        if not macos_build.asks_about_next(macos.bundle(str(self.helper)), certificate):
            return
        print("The application JobOS, through which the recorder works, is built again now. "
              "Where it comes out different, macOS asks again whether JobOS may record, and "
              "nothing is recorded until somebody at this Mac has answered."
              + (" So stay at the Mac until this command has ended."
                 if client_cli._at_a_terminal() else "")
              + (" This is the last time that an update asks this of you: JobOS signs the "
                 "application with a certificate that it has made on this Mac, and from now on "
                 "macOS goes by the certificate and not by the one build." if certificate else ""))

    def end(self, role: str) -> None:
        with self.trying(f"the {_NOUN[role]} could not be ended"):
            # Written down first: an update that breaks off after the end has then noted that the
            # role is its own to start. It is also the moment at which the recording stops.
            ends = {**self.journal["ends"], role: _now()}
            _write_journal(self.dirs, {**self.journal, "ends": ends})
            self.journal["ends"] = ends
            with autostart.still_waiting(
                    _say, f"Still waiting for the {_NOUN[role]} to end", _longest(role)):
                _end(autostart._way(role))
                gone = _gone(role)
            if not gone:
                raise autostart.Failed("it was told to end, and still runs")

    def copy_records(self) -> str | None:
        """Copy the server's records, where that was asked for. Returns None where they may be
        opened then, and otherwise why no server is started on them: without the copy they are
        opened only where that leaves them in the form that they have."""
        if not self.journal["copy_records"]:
            return None
        path = run.store_path(self.dirs)
        if path.exists():
            version = re.sub(r"[^\w.]+", "-", self.found.installed).strip("-")
            target = _unused(path.with_name(f"{path.name}.before-{version}"))
            try:
                _copy(path, target)
            except (sqlite3.Error, OSError) as error:
                why = _refused(error) if isinstance(error, OSError) else error
                return self.not_copied(path, target, str(why))
            print(f"The server's records were copied to {target}.", flush=True)
        else:
            print("This computer has no server's records, so none were copied.")
        self.journal["copy_records"] = False
        with contextlib.suppress(OSError):      # then the next `--finish` makes another copy
            _write_journal(self.dirs, self.journal)
        return None

    def not_copied(self, path: Path, target: Path, why: str) -> str | None:
        """Say that the copy was not made, and return what `copy_records` returns then."""
        needed = sum(file.stat().st_size for file in (path, path.with_name(f"{path.name}-wal"))
                     if file.exists())
        stays = _form(path) == store.SCHEMA
        self.fails(f"the server's records could not be copied to {target}: {why}. The copy takes "
                   f"{server_cli._megabytes(needed)} there."
                   + ("" if stays else
                      " Until it is made, the update does not open the records, because that can "
                      "bring them to a form that an older JobOS cannot read. A server that starts "
                      "before then, as by its entry at the next login, opens them all the same.")
                   + " `jobos update` without `--copy-records` goes on without a copy.")
        return None if stays else "its records are not copied yet"

    def open_records(self) -> str | None:
        """Open the server's records, which brings them to the form of this JobOS. Returns why no
        server can be started on them, and None where one can.

        A server of an older JobOS that a person started goes on with them in that form. Every
        command of this JobOS that opens the records leaves it in the same place, and what such a
        server writes without a number gets one at the next opening (`store.Store._number`)."""
        path = run.store_path(self.dirs)
        if not path.exists():
            return None
        form = _form(path)
        if form is not None and form < store.SCHEMA:
            print(f"The server's records in {path} are brought to the form of this JobOS now. A "
                  "JobOS older than this one cannot open them afterward.", flush=True)
        with self.trying("the server's records could not be opened"):
            try:
                store.Store(path).close()
                return None
            except store.StoreError:
                if (form or 0) <= store.SCHEMA:
                    raise
            self.newer, self.whole = form, False
        return "its records could not be opened"

    def build_helper(self) -> None:
        """Build the Mac's helper application again, unless it is noted to be made from the sources
        of this JobOS."""
        if self.helper is None:
            return
        from jobos.client.recorder import macos, macos_build

        app = macos.bundle(str(self.helper))
        if not self.helper_is_older:
            self.same.append(f"the helper application at {app}")
            return
        with self.trying(f"the helper application at {app} could not be built again"):
            # Where the tools are missing, the build looks for them first and says so.
            if self.can_build and autostart.runs("client"):
                print(f"The helper application at {app} is not known to be made from this JobOS, "
                      "and it is not replaced while a recorder runs. To have it built again, end "
                      "the recorder with `jobos client stop`, run `jobos update --finish`, and "
                      "start the recorder again.")
                return
            before = self.helper.read_bytes()
            place = None if app.parent == macos.app_dirs()[0] else str(app.parent)
            done = macos_build._command(argparse.Namespace(to=place), self.questions.append) == 0
            # Where the person left macOS's question, which follows a build, the application is in
            # place all the same, and the command has said what is left to do.
            if done or self.helper.read_bytes() != before:
                files.write_json(self.helper_note, _built(self.helper))
            else:
                self.whole = False

    def write_entry(self, role: str) -> None:
        """Write the entry of a role anew where it is not as this JobOS writes it."""
        if not self.found.roles[role].entry or self.found.roles[role].other:
            return
        how = autostart._way(role).how
        with self.trying(f"{how} could not be brought up to date"):
            if autostart.refresh(role):
                print(f"{autostart._capital(how)} was not as this JobOS writes it, and was written "
                      "anew.")
            else:
                self.same.append(how)

    def start(self, role: str, withheld: str | None) -> float | None:
        """Have the entry of a role start it, where the update has ended the role and nothing is
        `withheld` from it, the reason for which is given then. Returns for how many seconds the
        role had stopped, and None where it was not started or has not come up.

        A role of another JobOS that was ended starts again from that one, and None is returned of
        it: it is no role that this update brings in line. An older JobOS that does not know whose
        an entry is ends it before this one takes over, as in the first half on Windows."""
        ended, noun, gap = self.journal["ends"].get(role), _NOUN[role], None
        others = bool(self.found.roles[role].other)
        if ended is None or role == "server" and self.newer:
            return None
        with self.trying(f"the {noun} was not started again", role):
            if autostart.runs(role):
                return None     # it could not be ended, or a person has started it since
            if not self.found.roles[role].entry:
                starts = "jobos client icon on" if role == "icon" else f"jobos {role} run"
                print(f"The {noun} was ended by the update, and nothing starts it at login any "
                      f"more. So it was not started: `{starts}` starts it.")
            elif withheld:
                raise autostart.Failed(withheld)
            elif _started(role, others):
                gap = None if others else _now() - ended
            else:
                print(f"The {noun} was started again and had not come up within "
                      f"{autostart.STARTED_SECONDS} seconds. `{autostart._switch(role)} status` "
                      "says later whether it runs.")
            del self.journal["ends"][role]
        return gap

    def start_icon(self) -> float | None:
        """`write_entry` and `start` for the icon. What fails in them is said, and leaves nothing
        for another update to do."""
        whole = self.whole
        self.write_entry("icon")
        gap = self.start("icon", None)
        self.whole = whole
        return gap

    def tell_of_the_icon(self) -> None:
        """An older JobOS had no icon, and an update installs no entry. So whoever has their
        recorder started at login is told that there is one: they would miss its notifications. It
        is said again at each update, also to a person who has switched the icon off."""
        icon = self.found.roles.get("icon")
        if icon is None or icon.entry or icon.runs or icon.ended is not None:
            return
        recorder = self.found.roles["client"]
        if recorder.entry and not recorder.other:
            print(f"JobOS has an icon now. It {NOT_THERE}")

    def tell_what_is_recorded(self, records: bool = True) -> None:
        """Nobody is asked at an update, and this JobOS can record more than the one before it. So
        the person whose computer records is told what they were not told yet (`told.tell`), also
        where the recorder runs by hand or does not run: it records so once it is started again. One
        of another JobOS records what that one does. `records` is False where macOS keeps the screen
        from the recorder, or has yet to be asked about it."""
        if pairing.load(self.dirs) is not None and not self.found.roles["client"].other:
            told.tell(self.dirs, self.several, print, records)

    def tell_of_lost_words(self) -> None:
        """An install over JobOS can have removed what reads the words, and everything runs as
        before. So the person is told, at each update until they are read again (`words.lost`)."""
        from jobos import words

        for line in words.lost(self.dirs):
            print(line)

    def say_roles(self, gaps: dict[str, float | None], kept: bool) -> None:
        """Say which roles were started again, and which of those the next login does not start. Of
        each that a person started and that is not known to run from the installed JobOS, say how
        it is started again. `kept` is whether macOS keeps the recorder from the screen."""
        started = [role for role, gap in gaps.items() if gap is not None]
        started.sort(key=list(_NOUN).index)
        if started:
            who = autostart._capital(_joined([f"the {_NOUN[role]}" for role in started]))
            # How long the program was away is not how long the recording has a gap: the first
            # picture comes seconds after the start, and where the person paused it, none does.
            then = ("" if pairing.whose_pause(self.dirs) is not None else
                    ", and nothing is recorded until macOS has been answered" if kept else
                    ", and the recording begins some seconds after its start")
            gap = ("" if "client" not in started else
                   f" ({'the recorder' if len(started) > 1 else 'it'} had stopped for "
                   f"{server_cli._ago(gaps['client'])}{then})")
            print(f"{who} {'were' if len(started) > 1 else 'was'} started again from the "
                  f"installed JobOS{gap}.")
        for role in started:
            if not _starts_at_login(role):
                # macOS and Windows say where a person has switched it off, and systemd does not.
                off = autostart._switched_off(autostart._way(role))
                print(f"The {_NOUN[role]} does not start when you log in: "
                      + (off or f"its entry is switched off. `{autostart._switch(role)} on` "
                                "switches it on again."))
        for role, state in self.found.roles.items():
            if not state.runs or state.other:
                continue
            if state.asks and self.is_behind(role):
                print("The icon was left alone and goes on with the JobOS from before the update: "
                      "macOS still asks whether JobOS may give notifications, at the top right of "
                      "the screen, and that question goes for good with the icon. Once you have "
                      "answered it, `jobos update --finish` starts the icon again from the "
                      "installed JobOS.")
            elif _is(state.jobos, self.found.installed):
                if role not in started:
                    self.same.append(f"the {_NOUN[role]}")
            elif not state.by_entry:
                which = f"JobOS {state.jobos}" if state.jobos else "an older JobOS"
                again = (", end it with Ctrl-C in its terminal, then `jobos client icon run`."
                         if role == "icon" else
                         f": `jobos {role} stop`, then `jobos {role} run`.")
                print(f"The {_NOUN[role]} was started by hand and goes on with {which}. To start "
                      f"it again from the installed one{again}")

    def say_others(self) -> None:
        """Say of each role that is another JobOS's that it was left, and how this one gets it."""
        for role, state in self.found.roles.items():
            if state.other:
                print(f"{_left(role, state.other)} `{autostart._switch(role)} on` of this JobOS "
                      "takes it over.")
        if self.found.roles["server"].other and self.journal["copy_records"]:
            print("No copy of the server's records was made, because the update does not open "
                  "them.")

    def is_refused(self) -> bool:
        """Whether the recorder runs by its entry and macOS does not let it record the screen. The
        application is asked, which macOS opens as it opens the one that the recorder works
        through. A recorder that a person started in a terminal has that terminal's permissions,
        which only its own status tells, and one that did not answer is not known to be refused."""
        if self.helper is None or not _role(self.dirs, "client", None).by_entry:
            return False
        from jobos.client.recorder import macos

        self.allowed = macos.allowed(str(self.helper))
        return self.allowed.get("screen") is False

    def has_macos_ask(self) -> bool | None:
        """Have macOS ask about the application that was built, wait for the answers, and return
        whether it lets JobOS record the screen. None where macOS has not opened the application, so
        that nothing was asked. A Ctrl-C ends the wait and nothing else.

        Without a terminal nothing is waited for: an agent's tool ends a command after a while.
        Whatever ends this one, the application goes on asking."""
        from jobos.client.recorder import macos

        app, waits = self.questions[-1]["app"], client_cli._at_a_terminal()
        self.allowed = macos.allowed(app)
        print(client_cli._macos_asks(self.allowed, waits), flush=True)
        try:
            macos.ask(app, waits)
        except OSError as error:
            print(f"jobos: macOS did not open the helper application at {macos.bundle(app)}: "
                  f"{error}", file=sys.stderr)
            return None
        except KeyboardInterrupt:
            print()     # below the sign that the terminal wrote for the Ctrl-C
        if not waits:
            return False
        self.allowed = macos.allowed(app)
        return client_cli._macos_lets(self.allowed)

    def refresh_agents(self) -> None:
        known = hermes.known_agents(self.dirs)
        unlisted = _unlisted(self.dirs, known)
        for agent in [*known, *([unlisted] if unlisted else [])]:
            with self.trying(f"the plugin of the Hermes agent at {agent['home']} could not be "
                             "brought up to date"):
                print(hermes.refresh(self.dirs, agent))
        if unlisted:
            print("That agent was given JobOS before JobOS kept a list of its agents: `jobos "
                  "hermes install JOB` puts it on the list. An agent of another profile from that "
                  "time is not known here, and has the older plugin until `jobos hermes install "
                  "JOB --profile NAME`.")

    def refresh_entries(self) -> None:
        """The entries of `jobos connect` name the Python of the JobOS that made them. One that
        starts another JobOS is left to that one, as a role is."""
        if why := connect.not_all(self.dirs):
            self.fails(why)
        for entry in connect.entries(self.dirs):
            with self.trying(f"the entry `{entry.name}` in the settings of "
                             f"{connect.AGENTS[entry.agent].name} could not be brought up to date"):
                print(connect.refresh(self.dirs, entry))


# -- uv's part, and the command ---------------------------------------------------------------

def _ask_uv(words: list[str]) -> int:
    """Run uv in the place where it keeps this JobOS, and return the status with which it ends.
    Where this command is ended meanwhile, uv comes to its own end: it takes the installed JobOS
    away before the newer one is in its place, and ended in between it would leave no `jobos`
    command. A Ctrl-C reaches it by itself."""
    return subprocess.Popen(words, env={**os.environ, **network.for_uv(), **about.tool_places()},
                            **programs.of_the_person()).wait()


def _become(words: list[str]) -> None:
    """Go on as another program, in the place of this one."""
    os.execv(words[0], words)


def _not_begun(dirs: paths.Dirs, error: OSError, command: str) -> int:
    """Say that an update has done nothing, because it could not write down what it was about to do.
    `command` is what the person runs again. Returns the status of the command."""
    print("\n".join([f"jobos: the update did not begin: {_refused(error)}. Nothing was changed, "
                     f"and what runs goes on. Once that is put right, {command} goes on from here.",
                     *_idle(dirs)]), file=sys.stderr)
    return 1


def _is_whole() -> bool:
    """Whether the installed JobOS still starts after uv has failed. uv takes it away before the
    newer one is in its place, and can fail in between."""
    try:
        return subprocess.run([autostart._python(), *VERSION], stdin=subprocess.DEVNULL,
                              capture_output=True, timeout=60).returncode == 0
    except (OSError, subprocess.TimeoutExpired):
        return False


def _not_done(dirs: paths.Dirs, journal: dict, why: str, whole: bool = False) -> int:
    """Say why an update came to nothing, and what a person does then. Where uv has failed and the
    installed JobOS is `whole`, that is the same command: most often the network is away, and the
    install line needs one as well. It is for a JobOS that uv has damaged, and for a computer on
    which this command cannot do its work. Returns the status of the command."""
    # Of a role that an earlier update ended, the journal alone tells that it is to be started.
    ended = [role for role, at in journal["ends"].items() if at is not None]
    if not ended:
        files.remove(journal_file(dirs))
    if whole:
        said = (f"jobos: {why} Nothing was changed, and what runs goes on. If this computer has no "
                f"network now, run {_again_with(journal['copy_records'])} again once it has one.")
    else:
        said = (f"jobos: {why} The update has ended nothing. " + _with_install_line(
                    "The install line brings JobOS up to date as well, and installs it anew where "
                    "uv cannot upgrade it:",
                    "bring JobOS up to date as well, one after the other in PowerShell, and "
                    "install it anew where uv cannot upgrade it:")
                + f"\n{_by_other_means(journal['copy_records'])}")
    if ended:
        which = _joined([f"the {_NOUN[role]}" for role in ended])
        said += (f" `jobos update --finish` starts {which} again, which an earlier update had "
                 "ended.")
    print("\n".join([said, *_idle(dirs, ended)]), file=sys.stderr)
    return 1


def _upgrade(dirs: paths.Dirs, found: Found, journal: dict) -> int:
    """Have uv install the newest JobOS, and go on as the installed one. Returns only where one of
    the two failed. No role has been ended by then."""
    print("Asking uv for the newest ...", flush=True)
    why, whole = "uv did not bring JobOS up to date", False
    try:
        if _ask_uv([*found.uv, *UPGRADE]) == 0:
            why = "the installed JobOS did not start"
            _become([autostart._python(), *FINISH])
            return 0
        why += ". What it said stands above."
        whole = _is_whole()
    except OSError as error:
        why += f": {_refused(error)}."
    return _not_done(dirs, journal, why, whole)


# -- the window, on Windows ------------------------------------------------------------------

AGED = ("Windows runs only what it knows here, or may begin to (Smart App Control). So no package "
        "that JobOS needs is taken that is younger than a week.")
"""What the window says where `app_control.of_age` holds. Without it a person waits for the repair
of a library that came out yesterday."""

WAIT = "Type no other `jobos` command until that window asks for Enter. If it is closed before,"
"""What the command that opens the window says of it at its end. What is left to do then follows. An
agent reads no more than this of the window, and would type the next command at once."""


def _archive() -> str | None:
    """JobOS alone, with its extras, and the packed archive that uv's receipt says it was installed
    from, in the words in which uv is told to install that. None for every other source."""
    import tomllib      # which nothing else here needs

    try:
        with open(_environment() / "uv-receipt.toml", "rb") as file:
            [entry] = [each for each in tomllib.load(file)["tool"]["requirements"]
                       if each["name"] == "jobos"]
        if not entry.keys() <= {"name", "extras", "url"}:
            return None
        extras = f"[{','.join(entry['extras'])}]" if entry.get("extras") else ""
        return f"jobos{extras} @ {entry['url']}"
    except (OSError, ValueError, KeyError, TypeError):
        return None


def _fetched(uv: list[str], archive: str) -> str | None:
    """Have uv fetch and build the newest JobOS while everything goes on running, so that a network
    that is away or slow costs no recording. uv keeps what it has built, and upgrades from that
    without a network once nothing runs any more. What it installs here is thrown away. Returns the
    commit of the JobOS that was fetched, an empty text where that names none, and None where uv
    failed."""
    with tempfile.TemporaryDirectory(prefix="jobos-", ignore_cleanup_errors=True) as aside:
        if _ask_uv([*uv, "pip", "install", *app_control.of_age(), "--target", aside,
                    "--refresh-package", "jobos", "--python", autostart._python(), archive]) != 0:
            return None
        return about._packed(Path(aside, "jobos", about.COMMIT_FILE.name)) or ""


class Beside(NamedTuple):
    """Packages that uv puts beside JobOS in the window, in the place of an update: `jobos.words`
    has fetched and tried them."""

    asks: list[str]
    """What uv is asked, in the words of `engines.uv_words`."""

    then: list[str]
    """What the installed JobOS is asked once they are there, in the words of its command."""

    AGAIN = "`jobos words install`"
    """The command that a person runs again where it comes to nothing."""


def _anew(beside: Beside | None) -> list[str]:
    """What uv is asked where it has failed and left JobOS damaged: to install by force what it was
    to install, or in an update what is installed now, with its source and all that is beside it.
    The words are made while the receipt is there. uv upgrades nothing without one, and without
    `--force` it takes what is left of JobOS for the program of another, and leaves none. Where
    Windows judges programs, or watches them to do so, JobOS stays on the Python that it has: by the
    number uv takes one of its own where it has one, which nobody has signed."""
    if beside:
        return [*beside.asks, "--force"]
    *words, source = engines.uv_words()
    if app_control.state():
        words = engines.on_this_python(words)
    return [*words, _archive() or source, "--force"]


def _window_lines(uv: list[str], python: str, tool: Path, waits_for: list[int], mark: Path,
                  copy: bool, seconds: int = LEFT_SECONDS, fetched: bool = False,
                  beside: Beside | None = None) -> str:
    """What PowerShell does in the window. The first line opens `mark`, and the window holds it for
    as long as uv can be at work. Then it waits for the processes `waits_for` to end, and for
    `seconds` at most until nothing runs from the directory `tool`. uv is asked only then: it would
    remove a part of an installation that runs, and leave no `jobos` command. The installed JobOS
    finishes the update in every case, because the roles have to run again. `copy` is whether the
    person has asked for a copy of the records, and `fetched` whether uv has the newest JobOS
    already. It then goes without the network, and asks there only where that fails. uv is told
    where it keeps this JobOS, whatever the terminal says in which the command was typed. With
    `beside` uv puts those packages beside JobOS and updates nothing, and the JobOS that is there is
    asked what `beside` says once the roles run again.

    While the window holds the mark no other command of JobOS gets in uv's way (`update_window`).
    The installed JobOS would heed it too, so the window lets go of it before it asks that one
    anything, and a person can pause a recorder that runs again. Where a policy of the computer
    keeps PowerShell from what .NET has, it cannot hold the mark and only writes one, for which the
    command that has opened the window waits.

    A command can still have looked right before that, and a program that looks at every new file is
    in uv's way as well. uv then fails, and can have removed the environment by that time, or its
    receipt. So the window looks whether JobOS answers and has its receipt. Where it does not, it
    waits as before and has uv install JobOS anew (`_anew`), `AGAIN_TIMES` times at the most.

    Every word that is no plain one stands in single quotation marks, and nothing here needs a
    double one, which a command line would carry in another form. The request for Enter is a
    line that the window prints like the others, and not the words that `Read-Host` is given:
    Windows PowerShell 5.1 leaves those out of an output that another program reads, so a
    test there would not see what the window asks."""
    quoted = about.for_powershell

    def asks(words: str) -> str:
        """The lines that ask uv for this, and set `$LASTEXITCODE`."""
        asked = f"& {' '.join(map(quoted, uv))} {words}"
        return (f"""{asked} --offline
        if ($LASTEXITCODE -ne 0) {{
            {asked}
        }}""" if fetched else asked)

    holds = (f"try {{ $mark = [IO.File]::Open({quoted(mark)}, 'Create', 'Write', 'Read') }} "
             f"catch {{ Set-Content -LiteralPath {quoted(mark)} -Value $PID }}")
    places = "".join(f"\n{line}" for line in about.powershell_lines(
        {**about.tool_places(), **network.for_uv()}))
    install = "\n    ".join(f"Write-Host {quoted(line)}" for line in _with_install_line(
        "The install line installs it anew:",
        "install it anew, one after the other in PowerShell:").split("\n"))
    under = quoted(os.path.join(tool, ""))
    first = (" ".join(map(quoted, beside.asks)) if beside else
             " ".join([*UPGRADE, *map(quoted, app_control.of_age_beside_jobos())]))
    # Where uv chooses every package anew it has not fetched them, and would say at length that it
    # finds none.
    fetched = fetched and quoted("--reinstall") not in first
    begins = "uv installs what it has fetched ..." if fetched else "Asking uv for the newest ..."
    judged = f"\nWrite-Host {quoted(AGED)}" if app_control.state() else ""
    what, again = (("What reads the words is put beside JobOS", Beside.AGAIN) if beside else
                   ("JobOS is brought up to date", _again_with(copy)))
    failed = ("uv did not put it beside JobOS" if beside else "uv did not bring JobOS up to date")
    # What each of the two waits says once it has taken some seconds. A look at what runs takes time
    # of its own beside the second between two of them.
    ends = autostart.at_the_most(
        "Still waiting for the command that has opened this window to end the programs of JobOS",
        sum(map(_longest, _NOUN)))
    leaves = autostart.at_the_most(
        "Still waiting for what runs from the directory of JobOS to end", 2 * seconds)
    then = (f"""
if ($done) {{
    & {quoted(python)} -P -m jobos {' '.join(map(quoted, beside.then))}
}}""" if beside else "")
    return f"""{holds}{places}
Write-Host '{what} in this window. Leave it open until it asks for Enter.'{judged}
$done = $false
$whole = $true
$command = @(Get-Process -Id {','.join(map(str, waits_for))} -ErrorAction SilentlyContinue)
$second = 0
while ($command | Where-Object {{ -not $_.HasExited }}) {{
    if ($second -eq {autostart.STILL_SECONDS}) {{ Write-Host '{ends}' }}
    Start-Sleep -Seconds 1
    $second++
}}
foreach ($time in 0..{AGAIN_TIMES}) {{
    if ($time) {{
        {holds}
        Write-Host 'That has left JobOS damaged. uv installs it anew in {AGAIN_SECONDS} seconds ...'
        Start-Sleep -Seconds {AGAIN_SECONDS}
    }}
    foreach ($second in 0..{seconds}) {{
        $left = @(Get-Process | Where-Object {{
            $_.Path -and $_.Path.StartsWith({under}, 'OrdinalIgnoreCase') }})
        if (-not $left) {{ break }}
        if ($second -eq {autostart.STILL_SECONDS}) {{ Write-Host '{leaves}' }}
        Start-Sleep -Seconds 1
    }}
    if ($left) {{ break }}
    if ($time) {{
        {asks(' '.join(map(quoted, _anew(beside))))}
    }} else {{
        Write-Host '{begins}'
        {asks(first)}
    }}
    if ($mark) {{ $mark.Close() }}
    $done = $LASTEXITCODE -eq 0
    $whole = $done
    if (-not $done -and (Test-Path -LiteralPath {quoted(os.path.join(tool, 'uv-receipt.toml'))})) {{
        & {quoted(python)} {' '.join(VERSION)} 2>$null | Out-Null
        $whole = $LASTEXITCODE -eq 0
    }}
    if ($whole) {{ break }}
}}
if ($mark) {{ $mark.Close() }}
if ($left) {{
    Write-Host 'Windows cannot replace a program that runs, and from the directory of JobOS runs:'
    foreach ($process in $left) {{
        Write-Host ('    ' + $process.Path + ' (process ' + $process.Id + ')')
    }}
    if ($whole) {{
        Write-Host 'So uv was not asked. Run {again} again once that has ended.'
    }} else {{
        Write-Host 'Once that has ended, JobOS has to be installed anew.'
    }}
}} elseif (-not $done) {{
    Write-Host '{failed}. What it said stands above.'
    if ($whole) {{
        Write-Host 'Nothing was changed. If this computer has no network now, run'
        Write-Host '{again} again once it has one.'
    }}
}}
if (-not $whole) {{
    {install}
    Write-Host {quoted(_by_other_means(copy))}
}}
& {quoted(python)} {' '.join(FINISH)}{then}
Write-Host 'Press Enter to close this window.'
$null = Read-Host"""


def _open_window(words: list[str]) -> subprocess.Popen:
    """Start a program in a window of its own. It works in the home of the account: a directory in
    which a program works cannot be removed on Windows, and this one can be the tool's."""
    return subprocess.Popen(words, creationflags=NEW_CONSOLE, cwd=str(Path.home()))


def _has_begun(window: subprocess.Popen, mark: Path) -> bool:
    """Whether the window runs its lines, the first of which makes `mark`."""
    deadline = time.monotonic() + BEGIN_SECONDS
    while not mark.exists():
        if window.poll() is not None or time.monotonic() >= deadline:
            return False
        time.sleep(autostart.POLL_SECONDS)
    return window.poll() is None


def _in_a_window(dirs: paths.Dirs, found: Found, journal: dict) -> int:
    """Have a window ask uv and finish the update, and end what the journal names and this command,
    since uv can replace neither while it runs.

    What uv has to fetch it fetches first, where JobOS was installed from an archive. If that is the
    JobOS that is installed, nothing has to be replaced, and the update is finished here without a
    window, unless a package beside it can be too new for this Windows. Otherwise the window comes
    next. One that does not begin is closed, and every role runs on. After that its lines decide:
    they go on whether the roles were ended or not, and ask uv only where nothing is left that
    runs."""
    archive = _archive()
    if archive:
        print("Asking uv for the newest ...", flush=True)
        why = "uv did not fetch the newest JobOS"
        try:
            commit = _fetched(found.uv, archive)
        except OSError as error:
            return _not_done(dirs, journal, f"{why}: {_refused(error)}.")
        if commit is None:
            return _not_done(dirs, journal, f"{why}. What it said stands above.", whole=True)
        if (commit and commit == about._packed()
                and "--reinstall" not in app_control.of_age_beside_jobos()):
            return _Finish(dirs).run(journal["copy_records"])
    why, status = _hand_over(dirs, found, journal, fetched=archive is not None)
    if why is not None:
        return _not_done(dirs, journal,
                         f"the window in which the update goes on did not start{why}")
    print(f"The update goes on in the window that has opened, and ends there. {WAIT} "
          "`jobos update --finish` goes on from there.")
    return status


def _hand_over(dirs: paths.Dirs, found: Found, journal: dict, fetched: bool,
               beside: Beside | None = None) -> tuple[str | None, int]:
    """Open the window, and end what the journal names once it runs its lines. Returns why it did
    not begin, for the end of a sentence, and every role runs on then; or None and the status of
    this command, which ends now."""
    shell = program("powershell")
    mark = update_window.mark(dirs)
    if update_window.at_work(mark):
        return ": another one is at work on JobOS already.", 1
    if shell is None:
        return ": the program `powershell` was not found.", 1
    lines = _window_lines(found.uv, autostart._python(), _environment(), _own_line(), mark,
                          journal["copy_records"], fetched=fetched, beside=beside)
    try:
        # As a command and not as a script file, which a policy of the computer can forbid. The
        # profile of the person is such a file too.
        window = _open_window([*shell, "-NoProfile", "-Command", lines])
    except OSError as error:
        return f": {_refused(error)}.", 1
    try:
        with autostart.still_waiting(_say, "Still waiting for the window in which it goes on",
                                     BEGIN_SECONDS):
            begun = _has_begun(window, mark)
        if not begun:
            window.kill()
            return ".", 1
        update = _Finish(dirs, found)
        update.journal = journal
        for role in _recorder_last(found.by_entry):
            update.end(role)
    except BaseException:
        window.kill()       # or it would go on after a command that says that it was broken off
        raise
    return None, 0 if update.whole else 1


def hindered_beside(dirs: paths.Dirs) -> str | None:
    """Why packages cannot be put beside JobOS on this Windows now, and what to do. None where they
    can, and on every other system."""
    return _in_the_way(look(dirs), Beside.AGAIN) if autostart._system() == "win32" else None


def put_beside(dirs: paths.Dirs, beside: Beside, say: Callable[[str], None]) -> int:
    """Have a window put packages beside JobOS that uv has fetched already, and start again what is
    ended for it: what an entry for the login had started. `say` prints a sentence for the person,
    in the way of the command that asks for this. Returns the status of that command, which ends
    now, because it runs from the directory of the tool as well."""
    found = look(dirs)
    hindrance = _in_the_way(found, Beside.AGAIN)
    if hindrance:
        print(f"jobos: {hindrance}", file=sys.stderr)
        return 1
    if found.by_entry:
        say(_again(found.by_entry, "in a moment"))
    try:
        journal = _begin(paths.prepare(dirs), found, found.by_entry,
                         command=app_control.written())
    except OSError as error:
        print(f"jobos: nothing was put beside JobOS: {_refused(error)}. Nothing was changed, and "
              f"what runs goes on. Run {Beside.AGAIN} again once that is put right.",
              file=sys.stderr)
        return 1
    why, status = _hand_over(dirs, found, journal, fetched=True, beside=beside)
    if why is not None:
        if not any(at is not None for at in journal["ends"].values()):
            files.remove(journal_file(dirs))
        print(f"jobos: the window in which it goes on did not start{why} Nothing was changed, and "
              f"what runs goes on. {Beside.AGAIN} tries it again.", file=sys.stderr)
        return 1
    say(f"It goes on in the window that has opened, and ends there. {WAIT} "
        "`jobos update --finish` starts again what was ended.")
    return status


def _update(dirs: paths.Dirs, copy: bool) -> int:
    found = look(dirs)
    hindrance = _hindrance(found, copy)
    if hindrance:
        print("\n".join([f"jobos: {hindrance}", *_idle(dirs)]), file=sys.stderr)
        return 1
    print(_plan(found), flush=True)
    try:
        journal = _begin(paths.prepare(dirs), found, found.by_entry, copy=copy,
                         command=app_control.written())
    except OSError as error:
        return _not_begun(dirs, error, _again_with(copy))
    if autostart._system() == "win32":
        return _in_a_window(dirs, found, journal)
    return _upgrade(dirs, found, journal)


@contextlib.contextmanager
def _ends_as_by_ctrl_c() -> Iterator[None]:
    """Have an end from outside go the way of a Ctrl-C: that of a tool which ends what it has
    started (SIGTERM), and that of a terminal which is closed (SIGHUP). So the person is told what
    does not run, and a step after which the command goes on is followed by the start of what was
    ended. Only the first such signal counts, and one that is ignored, as under `nohup`, stays so.

    Of a terminal that is gone every write fails, and would do so in the middle of the steps that
    are left. What is said goes nowhere then."""
    streams = {name: getattr(sys, name) for name in ("stdout", "stderr")}
    terminals = [name for name, stream in streams.items() if stream and stream.isatty()]
    numbers = [getattr(signal, name) for name in ("SIGTERM", "SIGHUP") if hasattr(signal, name)]
    before = {number: signal.getsignal(number) for number in numbers}
    heeded = [number for number in numbers if before[number] is not signal.SIG_IGN]

    def ended(*_) -> None:
        for number in heeded:
            signal.signal(number, signal.SIG_IGN)
        for name in terminals:
            if not streams[name].isatty():
                setattr(sys, name, open(os.devnull, "w", encoding="utf-8"))
        raise KeyboardInterrupt

    for number in heeded:
        signal.signal(number, ended)
    try:
        yield
    finally:
        for number in heeded:
            signal.signal(number, before[number])
        for name in terminals:
            if getattr(sys, name) is not streams[name]:
                getattr(sys, name).close()
                setattr(sys, name, streams[name])


def _command(args: argparse.Namespace) -> int:
    with _ends_as_by_ctrl_c():
        return _run(args)


def _removed(receipt: str) -> int:
    """Name what an install over a JobOS with this receipt has removed that somebody had added, and
    the line that brings back all that was there. The status is 1 where the script that asks has to
    speak of the recognizers itself: where nothing else was there, and where there is no line."""
    from jobos import words

    names, line = engines.removed(receipt)
    ours = {package.partition("==")[0] for each in words.PACKAGES.values() for package in each}
    added = [name for name in names if name not in ours]
    if not added:
        return 1
    if len(added) < len(names):
        added.append("what reads the words")
    print("uv keeps beside JobOS only what an install names, and this one has removed "
          f"{_joined(added)}.", end=" ")
    if line is None:
        print("uv's receipt does not say all that JobOS needs to name a line for it. Install it "
              "again as you did before, before anything else.\n")
        return 1
    print(f"This line brings back all that was there. Run it before anything else:\n\n    {line}\n")
    return 0


def _run(args: argparse.Namespace) -> int:
    if args.removed:
        return _removed(os.environ.get("JOBOS_RECEIPT", ""))
    dirs = paths.dirs()
    if args.look:
        if args.finish or args.copy_records:
            args.refuse("--look goes with no other option")
        return newer.command(dirs, args.look)
    try:
        if args.finish:
            return _Finish(paths.prepare(dirs)).run(args.copy_records)
        return _update(dirs, args.copy_records)
    except KeyboardInterrupt:
        ends = (read_journal(dirs) or {"ends": {}})["ends"]
        ended = [role for role in autostart.roles()
                 if ends.get(role) is not None and not autostart.runs(role)]
        which = _joined([f"the {_NOUN[role]}" for role in ended])
        # Before anything was ended, uv may have been at work, and whether it has installed the
        # newer JobOS by then is not known here. The whole command is right in both cases.
        again = ("`jobos update --finish`" if ended or args.finish else
                 _again_with(args.copy_records))
        said = ("\njobos: the update was broken off"
                + (f", and {which} did not start again" if ended else "")
                + f". {again} goes on from there.")
        print("\n".join([said, *_idle(dirs, ended)]), file=sys.stderr)
        return 1
