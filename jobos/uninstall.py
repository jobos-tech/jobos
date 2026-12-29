"""`jobos uninstall`: take JobOS off this computer, and say what stays.

The command looks first. `look` finds what JobOS has put on this computer, changes nothing, and
returns it as a plan in three groups: what is removed, what is kept unless the person says
otherwise, and what was never JobOS's. The command prints the plan and asks twice, once about the
removal and once about the data. Nothing but a yes to the second question, or `--delete-data`,
removes a recording, a record or a setting.

A JobOS is known by its home, the three directories of `paths.dirs`. A second copy on the account
has a home and entries for a start at login of its own, and shares the rest with the first: the
tool and the temporary directory. What is shared stays as long as another home has an entry or a
role that runs (`_sharing`).

What goes from the three directories is what JobOS itself writes there, by the names and forms of
names in the table of `jobos.own_files`. One list of what is there (`own_files.walk`) is what the
plan and the second question are made from. A file that the table does not know and a link are the
person's: they are named, and stay.

What lies outside the three directories is known by its name as well. Every such name stands in a
list below, and a name with a part that changes is matched as a whole by the form in which JobOS
writes it, so that no file of the person's is taken for one of JobOS's. Of the places that the
recorder's settings name there, only the recordings in its ring are removed.

This JobOS only shows what it would remove. It says so after the questions, and removes nothing.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import plistlib
import re
import shlex
import shutil
import sqlite3
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import traceback
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Iterable

from jobos import autostart, files, hermes, own_files, paths, programs, ring
from jobos.client import deletions, describe, leaving, pairing
from jobos.client import run as client_run
from jobos.client.reader import browser
from jobos.own_files import Class, Entry, Kind
from jobos.server import run as server_run
from jobos.server import running
from jobos.setup import Terminal

ROLES = ("client", "server")
"""In the order in which they are named and ended: the recorder delivers to a server that may run
on this computer."""

_NOUN = {"server": "server", "client": "recorder"}

TOOL = "jobos"
"""The name under which uv keeps JobOS as a tool."""

ASK_SECONDS = 60
"""How long a program that is asked something may take to answer."""


# -- the names of what lies outside the three directories ------------------------------------

RING_FILES = ("status.json", "tracks.json", "recorder.lock")
"""What the recorder keeps beside the recordings: how it does, how much sound each side of a
recording has, and the file of its lock."""

CAPTURE_FILES = ("capture.json", "portal-token", "allow-screen.request")
"""What the recorder's capture module keeps in the directory that the setting `state_dir` names:
its last report, the desktop's permission to go on without asking, and a request to ask."""

_UNFINISHED = re.compile(own_files.UNFINISHED)

_SOCKET = re.compile(r"jobos-ring-([0-9]+)\.sock")
"""Where a recorder on Wayland gives out the picture of the screen, in the directory that
`XDG_RUNTIME_DIR` names, with the number of the recorder's process."""

_TO_PLAY = re.compile(r"jobos-play-[0-9]+-[a-z0-9_]{8}\.mp4")
"""A copy of a recording that the server of an earlier JobOS made to be played, in the temporary
directory. The later ones make it in their state directory (`jobos.server.play`)."""

_PICTURE = re.compile(r"[A-Za-z0-9_-]{1,64}-[0-9]+\.(?:jpg|[0-9]+\.tmp)")
"""A picture of the screen that an agent looked at, or one that was not written to its end. The
plugin (`jobos.hermes_plugin.tools`) writes them in a directory `jobos-screens` of the temporary
directory, below it in one with the short name of the job. An earlier one wrote no such name."""

_PICTURES_OF = re.compile(own_files._JOB)
"""The name of such a directory of a job."""


# -- the plan ----------------------------------------------------------------------------------

@dataclass(frozen=True)
class Thing:
    """Something that is on this computer, as the plan names it."""

    what: str
    path: Path | None = None
    """The directory in which it is, or the one that it is."""
    size: int = 0
    """How many bytes its files hold. 0 where that says nothing."""
    name: str = ""
    """What the question calls it, where `what` says more than what it is (`_first_question`)."""

    def __str__(self) -> str:
        said = f"{self.what}, {describe.size(self.size)}" if self.size else self.what
        return f"{said} in {self.path}" if self.path else said


@dataclass(frozen=True)
class Role:
    """The server or the recorder of this home."""

    name: str
    runs: bool | None
    """None where that cannot be told."""
    entry: str
    """What starts it at login, by its name in the system's own tools. Empty where nothing does."""
    stays: tuple[str, ...] = ()
    """What else can start it at login and is left as it is, in sentences (`_at_login`)."""

    @property
    def noun(self) -> str:
        return _NOUN[self.name]


@dataclass(frozen=True)
class Tool:
    """The JobOS that is installed: the environment of the Python that runs this command."""

    directory: Path
    uv: tuple[str, ...] = ()
    """The uv that was found, as the start of a command, by its whole path. It is the one that is
    asked, the one that removes the tool, and the one in the line for the hand."""
    beside: tuple[str, ...] = ()
    """The packages that were installed beside JobOS and go with it."""
    stays: str = ""
    """Why uv is not to remove it, as a sentence. Empty where it is."""
    waits: str = ""
    """What has to be so before uv's line removes a tool that stays, as the start of a sentence.
    Empty where that line would not remove this one, or something else with it."""


@dataclass(frozen=True)
class Ring:
    """Where the recorder keeps its recordings, as its settings say it."""

    place: Path | None
    """None where that is not known, where a link keeps this command away, or where the settings
    name a directory that is not there. Nothing works on the recordings then."""
    why: str = ""
    """Why there is none, as the end of a sentence."""
    whole: bool = True
    """Whether the settings give a whole path. Without one, whoever asks for the ring looks in the
    directory in which this command was started, or fails."""
    outside: tuple[Entry, ...] = ()
    """The recordings in it, where it is outside the three directories."""
    behind: Path | None = None
    """What the settings name, where `place` is None although it is known."""
    listed: bool = False
    """Whether that is a directory on the list all the same. Its recordings are on it then, and go
    or stay with the others."""


@dataclass(frozen=True)
class Plan:
    """What `look` has found on this computer."""

    dirs: paths.Dirs
    found: tuple[Entry, ...]
    """Everything that is in the three directories (`own_files.walk`). What the plan says of files,
    the second question, the removal and the summary are made from this list."""
    settings: dict | None
    """The recorder's settings, read once. None where the file holds none."""
    ring: Ring
    roles: tuple[Role, ...]
    """The roles that run now or are started at login."""
    known: pairing.Pairing | None
    waiting: tuple[deletions.Deletion, ...]
    """The deletions for which the server is asked once more."""
    pids: frozenset[int]
    """The numbers of the processes in which the roles of this home run."""
    sharing: str
    """For whom what all homes share stays (`_sharing`)."""
    tool: Tool
    shared: tuple[Thing, ...]
    """What another home uses as well. Without another home it is in `removed`."""
    removed: tuple[Thing, ...]
    kept: tuple[Thing, ...]
    data: tuple[str, ...]
    """What the second question is about: which of the recordings, the records and the settings are
    there, and the list of deletions where it stays with the recordings (`_list_that_stays`)."""
    foreign: tuple[str, ...]
    others: tuple[str, ...]
    """What is in the three directories and not JobOS's, by the directory that holds it."""
    system: tuple[tuple[str, str], ...]
    """What the system goes on keeping: each by its name, and in a sentence that says where."""
    notes: tuple[str, ...]
    """What else a person has to know before the answer, in sentences."""
    blocked: str = ""
    """What keeps this command from working on the list of deletions, as the end of a sentence."""
    unused: str = ""
    """Why nothing on the list of deletions goes on otherwise (`_deletions`)."""

    @property
    def held(self) -> bool:
        """Whether something that this command leaves can start a role of this home at login. The
        files stay then."""
        return any(role.stays for role in self.roles)

    @property
    def set_up(self) -> bool:
        """Whether there is anything of this home on the computer beside the tool, or may be: at
        the end of a link in the place of one of its directories, or in one that cannot be read."""
        return bool(self.removed or self.kept or self.held or any(
            one.error or one.kind is Kind.LINK and one.path == one.top for one in self.found))


def look(dirs: paths.Dirs) -> Plan:
    """What JobOS has put on this computer for the home `dirs`, and what becomes of it. Changes
    nothing itself. It asks `uv`, and what that writes when it is asked is its own.

    Raises `OSError` where one of the three directories cannot be read, or a file that says what
    waits for the server or where the recordings are. The plan would be silent about what is there,
    and a person would say yes to less than what goes.
    """
    settings = _recorder_settings(dirs)
    found = tuple(own_files.walk(dirs))
    ring_ = _ring(dirs, settings, found)
    listed = _processes()
    pids = _own_pids(dirs, ring_, listed)
    roles = tuple(role for role in (_role(name, dirs, ring_, pids, listed) for name in ROLES)
                  if role.runs is not False or role.entry or role.stays)
    known, (noted, unused) = pairing.load(dirs), _deletions(dirs)
    waiting = tuple(one for one in noted if one.request == deletions.WAITING)
    recorder = next((role for role in roles if role.name == "client" and role.runs is not False),
                    None)
    link = _link_in_the_way(dirs, _for_deletions(dirs))
    blocked = f"{link} is a link" if link else ""
    held = {role.name for role in roles if role.stays}
    server = next((role for role in roles if role.name == "server"), Role("server", False, ""))
    computers, unread = _computers(dirs, server.runs)
    tool, sharing = _tool(dirs, settings), _sharing(dirs, pids, listed)
    unsent, earlier = _unsent(dirs, ring_, known)
    # Where no recorder runs, every recording has its end.
    unfinished = _unfinished(dirs, noted, closed=recorder is None) if ring_.place else []
    # What the person has had deleted goes with the first yes, and is not among what is kept.
    deleted = {str(one.path) for _, those in unfinished if not blocked for one in those}
    stays = [one for one in found if one.path not in deleted]
    ringed = replace(ring_, outside=tuple(
        one for one in ring_.outside if one.path not in deleted))
    lasting = (None if ring_.place and not (blocked or unused)
               else _list_that_stays(dirs, found, ring_))
    # Where the place of the recordings is not known, none there goes with a yes either.
    asked = lasting if ring_.place or ring_.listed else None
    shared = () if held else tuple(_about_temporary())
    return Plan(
        dirs, found, settings, ring_, roles, known, waiting, pids, sharing, tool,
        shared if sharing else (),
        removed=(*_about_roles(roles), *_about_pairing(dirs, found, known, unsent, waiting),
                 *(() if blocked or held else _about_deletions(unfinished)),
                 *_about_stale_links(ROLES),
                 *(() if held else
                   (*_about_files(_without(found, lasting)), *_about_sockets())),
                 *(() if sharing else shared)),
        kept=() if held else tuple(thing for thing, _ in _kept(
            dirs, stays, ringed,
            _undelivered(dirs, ring_, [] if known else unsent, earlier, deleted), lasting)),
        data=() if held else _data(stays, ringed, asked),
        foreign=_foreign(settings, roles, tool), others=tuple(_others(found)),
        system=tuple(_system_keeps(dirs, settings, roles)),
        notes=(*unread, *_still_paired(computers or [], known),
               *_about_entries(dirs, roles, known is not None),
               *_unknown_places(settings, ring_),
               *_moved_files(settings, dirs), *_about_links(dirs, found), *_unread(found),
               *([_not_used(dirs, unused)] if unused else []),
               *(_not_carried_out(blocked) if blocked and unfinished and not held else [])),
        blocked=blocked, unused=unused)


def _and(words: Iterable[str]) -> str:
    """Several things as a person names them in a row."""
    *before, last = words
    return f"{', '.join(before)} and {last}" if before else last


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _quoted(*words: str) -> str:
    """Words of a command as the person's shell reads them unchanged: that of Linux and of a Mac,
    and on Windows PowerShell.

    Windows PowerShell 5.1 hands a word with a blank in it to a program between quotation marks. A
    backslash before the second mark makes that a letter, and the program would read the rest of
    the line as a part of the word. The path of a whole share ends in a backslash, and names the
    same place without it."""
    if autostart._system() != "win32":
        return shlex.join(words)
    words = tuple(word.rstrip("\\") if re.search(r"\s", word) else word for word in words)
    return " ".join(word if re.fullmatch(r"[\w.:/\\=-]+", word) else _in_quotes(word)
                    for word in words)


def _in_quotes(word: str) -> str:
    """A word in quotation marks for PowerShell, to which four more characters are such a mark."""
    return "'" + re.sub("['\u2018-\u201b]", lambda mark: mark[0] * 2, word) + "'"


def _jobos(*words: str) -> str:
    """A command of JobOS for the home of this run, to be typed by a person: without its home it
    would work on the ordinary one."""
    home = autostart._home()
    return _quoted("jobos", *(["--home", home] if home else []), *words)


def _about_roles(roles: Iterable[Role]) -> list[Thing]:
    """The roles and what starts them, those of which the same is true in one line."""
    alike: dict[tuple[bool | None, bool], list[str]] = {}
    for role in roles:
        if role.runs is False and not role.entry:
            continue        # what can start it stays, and is named with that
        alike.setdefault((role.runs, bool(role.entry)), []).append(f"the {role.noun}")
    said = []
    for (runs, starts), nouns in alike.items():
        who, several = _and(nouns), len(nouns) > 1
        if runs is False:
            said.append(Thing(f"what starts {who} at login"))
            continue
        now = (f"which {'run' if several else 'runs'} now" if runs
               else f"if {'they run' if several else 'it runs'}, which cannot be told")
        said.append(Thing(f"{who}, {now}"
                          + (f", and what starts {'them' if several else 'it'} at login"
                             if starts else ""), name=who))
    return said


def _about_stale_links(roles: Iterable[str]) -> list[Thing]:
    return [Thing(f"the link {link.name}, with which systemd started the {_NOUN[role]} at login "
                  "and whose unit is gone,", link.parent,
                  name="what systemd has kept of a start at login")
            for role in roles if (link := _stale_link(role))]


def _about_entries(dirs: paths.Dirs, roles: Iterable[Role], paired: bool) -> list[str]:
    """What this command leaves that can start a role of this home at login, and what stays with
    it, as sentences. The pairing of a computer that is `paired` ends all the same."""
    held = [f"{' '.join(role.stays)} {_until(role.name)}" for role in roles if role.stays]
    there = [str(one) for one in dict.fromkeys(_three(dirs)) if one.exists()]
    if held and there:
        held.append(f"So JobOS's directories stay for now, with everything "
                    f"{'but the pairing ' * paired}in them: {_and(there)}.")
    return held


def _about_pairing(dirs: paths.Dirs, found: Iterable[Entry], known: pairing.Pairing | None,
                   unsent: list[ring.Segment],
                   waiting: Iterable[deletions.Deletion]) -> list[Thing]:
    """The pairing, and each deletion that waits for the server: it goes with the pairing, whether
    or not the server takes it before.

    The files of a pairing are there by their names also where the pairing is none to
    `pairing.load`, because its file is damaged. It can hold a token all the same."""
    said, now, left = [], time.time(), _files(found, Class.PAIRING)
    if known is not None:
        first = (f"; {_recordings(len(unsent))} {_is(unsent)} offered to it first, for at most "
                 f"{leaving.LEAVE_SECONDS} seconds" if unsent else "")
        name = f"the pairing with {_job(known)}"
        said.append(Thing(f"{name} (the server is told{first})", name=name))
    elif left:
        said.append(Thing("what is left of a pairing", dirs.config,
                          sum(one.size for one in left)))
    for one in waiting:
        how = (f"waits for the server at {one.server}" if one.answer is None
               else f"the server at {one.server} has not finished yet")
        said.append(Thing(f"a deletion that {how}, of what this computer recorded "
                          f"{_stretch(one, now)} (the server is asked once more)",
                          name="a deletion that waits for the server"))
    return said


def _about_deletions(unfinished: Iterable[tuple[deletions.Deletion, list[deletions.Held]]]
                     ) -> list[Thing]:
    """What is still here of the stretches that the person has had deleted, and of what had been
    deleted on the server. The recorder would remove it once it can, and there will be no
    recorder."""
    return [Thing(f"{_recordings(len(held))} {_whose(one, 'have had')} and which {_is(held)} still "
                  "here", size=sum(recording.size for recording in held),
                  name="recordings that you have had deleted" if one.names is None
                  else "recordings whose time was deleted on the server")
            for one, held in unfinished if held]


def _whose(one: deletions.Deletion, had: str) -> str:
    """Which recordings a deletion is for, as what follows on their number. One that has their names
    was made on the server (`deletions.remove_named`), and says of no stretch that it was theirs."""
    if one.names is not None:
        return "whose time was deleted on the server"
    return f"{_stretch(one, time.time())}, which you {had} deleted"


def _stretch(one: deletions.Deletion, now: float) -> str:
    return f"from {describe.moment(one.first, now)} to {describe.moment(one.last, now)}"


def _deletions(dirs: paths.Dirs) -> tuple[list[deletions.Deletion], str]:
    """The deletions that are not finished, each with the end of its stretch, and why nothing on
    their list goes on, where nothing does. That is where it cannot be read, or where an entry has
    values that JobOS does not write: by such a one more would be removed than anybody has asked
    for, and what else the list was to say cannot be told.

    A stretch that reached to the present ends when it was asked for, as the recorder has it end.
    What was recorded since then nobody asked to have deleted, whoever has paused recording."""
    try:
        noted = deletions.entries(dirs)
    except deletions.Unreadable as error:
        return [], (error.strerror or str(error)).rstrip(".")
    noted = [replace(one, last=one.asked) if one.last is None else one for one in noted]
    if not all(_is_as_written(one, time.time()) for one in noted):
        return [], "it holds a deletion that JobOS has not written"
    return noted, ""


def _is_as_written(one: deletions.Deletion, now: float) -> bool:
    """Whether the values of an entry are such as JobOS writes: a stretch that was over when it was
    asked for or some seconds later, or names (`deletions.remove_named`)."""
    if one.names is not None:
        return bool(one.names) and (one.first, one.last) == (0, 0)
    return 0 <= one.first < min(one.last, one.asked) and max(one.last, one.asked) <= now


def _unfinished(dirs: paths.Dirs, noted: Iterable[deletions.Deletion], closed: bool = True
                ) -> list[tuple[deletions.Deletion, list[deletions.Held]]]:
    """Those of these deletions of which something is still on this computer, each with its
    recordings. It has none where nobody can tell, because the ring is not there now
    (`deletions.as_they_stand`). One that was finished is asked too, for as long as it is on the
    list: a disk that was away can bring a recording back. `closed` is whether no recorder has a
    recording open."""
    unknown = pairing.ring_unknown(dirs) is not None
    found = ((one, deletions.held_for(dirs, one, closed or one.shut)) for one in noted)
    return [(one, held) for one, held in found if held or unknown]


def _of_what_is_here(dirs: paths.Dirs, noted: list[deletions.Deletion],
                     ring_: Ring) -> list[deletions.Deletion]:
    """Those of these deletions of which something is on this computer, or can be. Where the place
    of the recordings is not known nobody can tell, whatever the list itself says of one."""
    if not (ring_.place or ring_.behind):
        return noted
    return [one for one, _ in _unfinished(dirs, noted)]


def _unsent(dirs: paths.Dirs, ring_: Ring, known: pairing.Pairing | None
            ) -> tuple[list[ring.Segment], list[ring.Segment]]:
    """What of the ring no server has and no deletion covers. First what was recorded for the
    pairing `known`, which a pass delivers, and then what an earlier pairing has left, which none
    does. While `known` is in force and the end of each deletion is written down, that is
    `client_run.unsent` and `client_run.of_an_earlier_pairing`. Nothing where the place of the ring
    is not known, or where the list of deletions cannot be used."""
    noted, unused = _deletions(dirs)
    if unused or not ring_.place:
        return [], []
    there = pairing.ring_dir(dirs)
    have = client_run.delivered(there, client_run.uploaded_file(dirs)) | {
        held.path.name for one in noted     # as `deletions.covered` has it
        for held in deletions.held_for(dirs, one, closed=not one.unfinished())
        if held.path.parent == there}
    found = [one for one in ring.list_segments(there)
             if one.name not in have and not ring.holds_nothing(there / one.name)]
    try:
        since = 0 if known is None else pairing.recorded_since(dirs, known)
    except OSError:
        since = 0       # as those two have it
    return ([one for one in found if one.start >= since],
            [one for one in found if one.start < since])


def _job(known: pairing.Pairing) -> str:
    return str(known.job.get("name") or known.job.get("slug") or "its job")


def _recordings(count: int) -> str:
    return f"{count} recording{'' if count == 1 else 's'}"


def _is(things: Iterable) -> str:
    return "is" if len(list(things)) == 1 else "are"


# -- programs ----------------------------------------------------------------------------------

def program(name: str) -> list[str] | None:
    """A program that this command runs or names, as the start of a command. None where this
    computer has none."""
    if name == "chrome-use":
        return browser.program()
    if name == "hermes":
        return hermes.program()
    found = programs.find(name, autostart._system())
    if found is None and name == "uv":
        # Where uv's own installer puts it. The directory is on the `PATH` of terminals that were
        # opened afterward, and of no other.
        ending = ".exe" if autostart._system() == "win32" else ""
        named = os.environ.get("XDG_BIN_HOME")
        found = next((str(place) for place in (Path(named or "", "uv" + ending),
                                               Path.home() / ".local" / "bin" / ("uv" + ending))
                      if place.is_absolute() and os.access(place, os.X_OK)), None)
    return [os.path.abspath(found)] if found else None


class Refused(Exception):
    """A program is not there or did not do what it was started for. The text says why."""


def _do(*words: str, start: Iterable[str] | None = None) -> str:
    """What a program prints that ends well. `start` is how a command of it begins, where that is
    known. Raises `Refused` where it does not end well."""
    start = start or program(words[0])
    if start is None:
        raise Refused(f"the program `{words[0]}` was not found")
    try:
        done = subprocess.run([*start, *words[1:]], stdin=subprocess.DEVNULL, capture_output=True,
                              encoding="utf-8", errors="replace", timeout=ASK_SECONDS,
                              **programs.quiet())
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Refused(f"`{' '.join(words)}` failed: {_why(error)}") from None
    if done.returncode != 0:
        said = " ".join((done.stderr.strip() or done.stdout.strip()).split())
        raise Refused(f"`{' '.join(words)}` failed: {said or f'status {done.returncode}'}")
    return done.stdout


def _ask(*words: str, start: Iterable[str] | None = None) -> str | None:
    """What a program answers on its standard output; None where it is not there or fails."""
    try:
        return _do(*words, start=start)
    except Refused:
        return None


def _last_line(said: str | None) -> str:
    """The last line of an answer. A notice can stand before what was asked for."""
    lines = (said or "").strip().splitlines()
    return lines[-1].strip() if lines else ""


# -- the roles of this home and of others ------------------------------------------------------

@dataclass(frozen=True)
class Process:
    """A program of this account that runs a role of JobOS."""

    pid: int
    parent: int
    role: str
    """Empty where the system does not show the command line of the program."""
    dirs: paths.Dirs | None
    """The home that it runs for. None where the system does not tell."""


def _role_of(words: list[str]) -> tuple[str, str] | None:
    """The role that a command line runs, and what it names with `--home`, which is empty where it
    names nothing. None where it runs none.

    The line begins with JobOS's command, or with a Python that runs it as the module or by its
    path. On a Mac the helper application stands before that Python, starts it and ends with it. A
    program that was handed such a line, as `ssh` or `tmux` can be, runs no role here, and a person
    who is told to end the role must not be given its number."""
    names = [re.split(r"[/\\]", word)[-1].lower().removesuffix(".exe") for word in words]
    at = 2 if names[:2] == ["jobos", "run"] else 0
    if re.fullmatch(r"(?:python|pypy)[0-9.]*[a-z]*", "".join(names[at:at + 1])):
        at += 1
        while words[at:at + 1] and words[at].startswith("-") and words[at] != "-m":
            at += 2 if words[at] in ("-W", "-X") else 1
        at += words[at:at + 1] == ["-m"]
    if names[at:at + 1] != ["jobos"]:
        return None
    home, rest = "", words[at + 1:]
    if rest[:1] == ["--home"]:
        home, rest = "".join(rest[1:2]), rest[2:]
    elif rest and rest[0].startswith("--home="):
        home, rest = rest[0].removeprefix("--home="), rest[1:]
    return (rest[0], home) if rest[1:2] == ["run"] and rest[0] in ROLES else None


def _words_of_windows(line: str) -> list[str]:
    """The words of a command line, as a program on Windows takes it apart. Between quotation marks
    a blank ends no word. Backslashes are letters but for those before a quotation mark, where two
    stand for one, and one that is left over makes the mark a letter."""
    words, word, quoted = [], None, False
    for mark, blank, text in re.findall(r'(\\*")|([ \t]+)|(\\+|[^\\" \t]+)', line):
        if blank and not quoted:
            words += [] if word is None else [word]
            word = None
        elif mark:
            before = len(mark) - 1
            word = (word or "") + "\\" * (before // 2) + '"' * (before % 2)
            quoted ^= before % 2 == 0
        else:
            word = (word or "") + blank + text
    return words + ([] if word is None else [word])


def _words_of_a_mac(line: str) -> list[str]:
    """The words of a command line that the system tells with a blank after each and no sign where a
    word has one in it. A whole path goes on to the first blank at which something is there."""
    words = []
    while line := line.strip(" "):
        ends = [blank.start() for blank in re.finditer(" +|$", line)]
        begins = line.find("/") if line.startswith(("/", "--home=/")) else len(line)
        end = next((at for at in ends if at > begins and os.path.lexists(line[begins:at])), ends[0])
        words.append(line[:end])
        line = line[end:]
    return words


def _processes() -> list[Process] | None:
    """The programs of this account that run a role of JobOS, of whichever home, and those whose
    command lines the system does not show. None where it does not tell what runs."""
    system = autostart._system()
    if system.startswith("linux"):
        return _processes_of_linux(Path("/proc"))
    if system == "win32":
        # The list has the programs of every account. One that is shut to this account shows no
        # command line, and in a window with an administrator's rights each shows its own.
        said = _ask("powershell", "-NoProfile", "-NonInteractive", "-Command",
                    "[Console]::OutputEncoding = [Text.Encoding]::UTF8; "
                    "$me = [Security.Principal.WindowsIdentity]::GetCurrent().User.Value; "
                    "Get-CimInstance Win32_Process | Where-Object { "
                    "$_.CommandLine -notmatch 'jobos' -or "
                    "(Invoke-CimMethod -InputObject $_ -MethodName GetOwnerSid).Sid -eq $me } | "
                    "ForEach-Object { '{0} {1} {2}' -f "
                    "$_.ProcessId, $_.ParentProcessId, $_.CommandLine }")
    else:
        said = _ask("ps", "-xww", "-o", "pid=,ppid=,command=")
    if not said:
        return None
    apart, found = _words_of_windows if system == "win32" else _words_of_a_mac, []
    for line in said.splitlines():
        numbers = re.fullmatch(r"\s*([0-9]+)\s+([0-9]+)(?:\s+(.*))?", line)
        words = apart(numbers[3] or "") if numbers else []
        role, home = _role_of(words) or ("", "")
        if role or numbers and not words:
            # Without `--home` the home is in the environment of the process, which neither of
            # these two lists shows.
            of = paths.dirs({"JOBOS_HOME": home}) if Path(home).is_absolute() else None
            found.append(Process(int(numbers[1]), int(numbers[2]), role, of))
    return found


def _processes_of_linux(proc: Path) -> list[Process] | None:
    """`_processes` as Linux tells it, where a process shows its account the environment that it
    was started with too."""
    try:
        numbers = [name for name in os.listdir(proc) if name.isdecimal()]
    except OSError:
        return None
    found = []
    for number in numbers:
        at, parent, role = proc / number, 0, ""
        try:
            if os.stat(at).st_uid != os.getuid():
                continue
            words = (at / "cmdline").read_bytes().decode("utf-8", "surrogateescape").split("\0")
            role, home = _role_of(words) or ("", "")
            if not role:
                continue
            parent = int((at / "stat").read_text(errors="replace").rpartition(")")[2].split()[1])
            started = (at / "environ").read_bytes().decode("utf-8", "surrogateescape")
            env = dict(one.split("=", 1) for one in started.split("\0") if "=" in one)
            if home:
                env["JOBOS_HOME"] = os.path.join(os.readlink(at / "cwd"), home)
        except PermissionError:
            # It is there, and what is not shown of it cannot be told.
            found.append(Process(int(number), parent, role, None))
        except (OSError, ValueError, IndexError):
            continue        # it has ended meanwhile
        else:
            found.append(Process(int(number), parent, role,
                                 paths.dirs(env, "linux", env.get("HOME"))))
    return found


def _own_pids(dirs: paths.Dirs, ring_: Ring, listed: list[Process] | None) -> frozenset[int]:
    """The numbers of the processes that run a role of this home, as each role wrote its own down,
    and of those that started them and stay for as long, with the same words in their command
    lines. On Windows these are two, the command `jobos` and the Python of the tool's environment,
    and on a Mac it is the helper application.

    A number outlives a role that was killed. Where the list of the programs shows another program
    under it by now, it is none of a role."""
    wrote = {"server": running.state_file(dirs),
             **({"client": pairing.ring_dir(dirs) / "status.json"} if ring_.whole else {})}
    shown = {one.pid: one.role for one in listed or []}
    pids = {pid for role, path in wrote.items()
            if isinstance(pid := autostart._wrote(path).get("pid"), int)
            and (listed is None or shown.get(pid) in (role, ""))}
    parents = {one.pid: one.parent for one in listed or [] if one.role}
    for pid in [*pids]:
        while parents.get(pid) in parents and parents[pid] not in pids:
            pid = parents[pid]
            pids.add(pid)
    return frozenset(pids)


def _is_ours(process: Process, dirs: paths.Dirs, pids: frozenset[int]) -> bool:
    """Whether a process runs a role of the home `dirs`. One home can be written in two ways."""
    if process.dirs is None:
        return process.pid in pids
    return _is_one_home(process.dirs, dirs)


def _is_one_home(one: paths.Dirs, other: paths.Dirs) -> bool:
    return all(map(paths.is_one_place, _three(one), _three(other)))


def _role(name: str, dirs: paths.Dirs, ring_: Ring, pids: frozenset[int],
          listed: list[Process] | None) -> Role:
    return Role(name, _runs(name, dirs, ring_, pids, listed), *_at_login(name, dirs))


def _runs(role: str, dirs: paths.Dirs, ring_: Ring, pids: frozenset[int],
          listed: list[Process] | None) -> bool | None:
    """Whether the role of this home runs. None where that cannot be told, and then nothing that it
    uses may be removed either.

    It runs where the commands that end one find it, and where the list of the programs shows it: a
    server that has no time to answer is found by the list alone. Where those commands cannot tell,
    the list decides. A recorder is found by its ring, for which the settings have to give a whole
    path."""
    if any(one.role == role and _is_ours(one, dirs, pids) for one in listed or []):
        return True
    try:
        told = (running.runs(dirs) if role == "server"
                else autostart.runs(role) if ring_.whole else None)
    except OSError:
        told = None
    if told is not None:
        return told
    # The list does not tell where it shows no command line under a number that a role wrote down,
    # or a recorder without its home.
    untold = listed is None or any(
        one.dirs is None and (not one.role and one.pid in pids or one.role == role == "client")
        for one in listed)
    return None if untold else False


def _at_login(role: str, dirs: paths.Dirs) -> tuple[str, tuple[str, ...]]:
    """What starts the role of this home at login: the entry that this command removes, by its name
    in the system's own tools, and in sentences each that it leaves, with how it goes.

    JobOS names an entry by the home as somebody wrote it (`autostart._suffix`), and one home can be
    written in several ways. The entry with the name for this home goes, where it runs the role for
    this home. One that does not can be a person's, and one with another name was not made from
    here. Both stay, and what the role uses stays with them.

    Where the system does not tell which entries there are, the one of this home is taken to be
    there."""
    try:
        own = autostart._way(role).how
    except autostart.Unsupported:
        return "", ()
    starts = _starts()
    if starts is None:
        return own, ()
    entry, stays, noun = "", [], _NOUN[role]
    for one in starts:
        if one.role != role:
            continue
        if one.is_for(dirs) and one.own:
            entry = own
        elif one.is_for(dirs):
            named = f", which it names as {one.home}" if one.home else ""
            stays.append(f"{_capital(one.how)} starts the {noun} of this home too{named}. "
                         f"{one.by_hand}")
        elif one.own and one.home is None:
            stays.append(f"{_capital(own)} does not run the {noun} as JobOS has it run, so it can "
                         "be yours and is left as it is. Remove it, or give it a name of its own.")
    return entry, tuple(stays)


def _stale_link(role: str) -> Path | None:
    """The link with which systemd starts the unit of this home at login, where that unit is not
    there: somebody has removed its file and not the link. It is JobOS's own where it leads to the
    place of that unit. With a unit that is there, the link goes as the unit does."""
    try:
        way = autostart._way(role)
        if not isinstance(way, autostart._Systemd) or os.path.lexists(way.path):
            return None
        link = way.path.parent / "default.target.wants" / way.unit
        leads_to = Path(os.path.normpath(link.parent / os.readlink(link)))
    except (autostart.Unsupported, OSError):
        return None
    return link if paths.is_one_place(leads_to, way.path) else None


def _until(role: str) -> str:
    """What follows on what keeps a role from being ended for good."""
    return (f"Until then everything that the {_NOUN[role]} uses stays. `{_jobos('uninstall')}` "
            "then goes on with it.")


def _sharing(dirs: paths.Dirs, pids: frozenset[int], listed: list[Process] | None) -> str:
    """The other JobOS of this account that have an entry for a start at login or a role that
    runs, as the end of a sentence that says for whom something stays. Empty where there is none.

    Where it cannot be told what runs or what has an entry, one is taken to be there. What the
    copies share is then left for the person to remove, and not taken from under a program that
    uses it.
    """
    found: dict[str, list[str]] = {}
    starts = _starts()
    for one in starts or []:
        if not one.is_for(dirs) and not (one.own and one.home is None):
            found.setdefault(one.home or "", []).append(one.how)
    for one in listed or []:
        if one.role and not _is_ours(one, dirs, pids):
            root = None if one.dirs is None else _common_parent(one.dirs)
            why = found.setdefault(str(root or ""), [])
            said = f"its {_NOUN[one.role]} runs"
            if said not in why:
                why.append(said)
    if found:
        return _and(f"the JobOS {f'in {home}' if home else 'that has no `--home`'} "
                    f"({', '.join(why)})" for home, why in found.items())
    untold = [what for what, told in (("what starts at login", starts),
                                      ("which programs run", listed)) if told is None]
    if untold:
        return ("another JobOS of this account, should there be one: this system did not say "
                f"{_and(untold)}")
    return ""


def _words_of_file(path: Path) -> list[str]:
    """The words of the command that a unit of systemd or an agent of launchd runs. Empty where the
    file does not tell: its name is all there is then."""
    try:
        if path.suffix == ".plist":
            return [str(word) for word in plistlib.loads(path.read_bytes())["ProgramArguments"]]
        line = re.search("^ExecStart=(.*)$", path.read_text(encoding="utf-8"), re.M)
        return [word.replace("%%", "%").replace("$$", "$")
                for word in shlex.split(line[1] if line else "")]
    except Exception:       # whatever `plistlib` finds amiss in a file that is no agent's
        return []


NO_MORE_ITEMS = 259
"""What Windows calls the error with which a list in the registry ends."""


@dataclass(frozen=True)
class Start:
    """An entry by which the system starts a role of a JobOS at login."""

    role: str
    """The role that its name says."""
    how: str
    """Its name in the system's own tools."""
    by_hand: str
    """How a person removes it, as a sentence."""
    own: bool
    """Whether this is the name that JobOS gives it for this home, as the home is written now."""
    home: str | None
    """What its command names with `--home`, empty where that names nothing. None where the command
    does not run the role."""

    def is_for(self, dirs: paths.Dirs) -> bool:
        """Whether it starts the role for the home `dirs`."""
        if self.home is None or self.home and not Path(self.home).expanduser().is_absolute():
            return False
        login = {name: value for name, value in os.environ.items() if name != "JOBOS_HOME"}
        return _is_one_home(paths.dirs({**login, "JOBOS_HOME": self.home}), dirs)


def _starts() -> list[Start] | None:
    """What has the form of an entry of JobOS for a start at login, of whichever home. None where
    the system does not tell what there is."""
    try:
        own = {autostart._way(role).how for role in ROLES}
    except autostart.Unsupported:
        return []
    system, found = autostart._system(), []

    def note(role: str, how: str, name: str, words: list[str], path: Path | None = None) -> None:
        told = _role_of(words)
        if how in own and path and own_files.is_link(path):
            told = None         # a person's, whatever it leads to
        found.append(Start(role, how, _entry_by_hand(name, path), how in own,
                           told[1] if told and told[0] == role else None))

    if system == "win32":
        winreg = autostart._winreg()
        try:
            opened = winreg.OpenKey(winreg.HKEY_CURRENT_USER, autostart.RUN_KEY)
        except FileNotFoundError:
            return []
        except OSError:
            return None
        with opened as key:
            for at in range(100_000):
                try:
                    name, line, _ = winreg.EnumValue(key, at)
                except OSError as error:
                    if NO_MORE_ITEMS in (getattr(error, "winerror", None), error.errno):
                        break
                    return None
                if named := re.fullmatch(r"JobOS (server|client)(?: [0-9a-f]{8})?", name):
                    note(named[1], f'the value "{name}" of the registry key '
                                   f"HKCU\\{autostart.RUN_KEY}", name, _words_of_windows(str(line)))
        return found
    directory, form = (
        (Path.home() / "Library" / "LaunchAgents", re.escape(autostart.AGENT)
         + r"\.(server|client)(?:\.[0-9a-f]{8})?\.plist") if system == "darwin" else
        (autostart._config_home() / "systemd" / "user",
         r"jobos-(?:[0-9a-f]{8}-)?(server|client)\.service"))
    try:
        there = _matching(directory, re.compile(form))
    except OSError:
        return None
    for path in there:
        role = re.fullmatch(form, path.name)[1]
        if system == "darwin":
            note(role, f"the launchd agent {path.stem}", path.stem, _words_of_file(path), path)
        else:
            note(role, f"the systemd user unit {path.name}", path.name, _words_of_file(path), path)
    return found


def _matching(directory: Path, form: re.Pattern) -> list[Path]:
    """What is in `directory` under a name that is wholly of this form. Nothing where there is no
    such directory. Raises `OSError` where it does not let itself be read."""
    try:
        return [directory / name for name in sorted(os.listdir(directory))
                if form.fullmatch(name)]
    except (FileNotFoundError, NotADirectoryError):
        return []


def _readable(directory: Path, form: re.Pattern) -> list[Path]:
    """`_matching`, for what is left where it is when the system does not show it."""
    try:
        return _matching(directory, form)
    except OSError:
        return []


def _common_parent(dirs: paths.Dirs) -> Path | None:
    """The one directory that holds the three, where there is one: that of `JOBOS_HOME`, and on
    Windows and a Mac the one that is made with them."""
    parents = {directory.parent for directory in _three(dirs)}
    return parents.pop() if len(parents) == 1 else None


# -- the files ---------------------------------------------------------------------------------

@dataclass(frozen=True)
class Group:
    """Files of the list of which the plan and the summary say one thing."""

    what: str
    path: Path
    """The directory in which they are."""
    files: tuple[Entry, ...]

    @property
    def thing(self) -> Thing:
        return Thing(self.what, self.path, sum(one.size for one in self.files))


def _three(dirs: paths.Dirs) -> tuple[Path, Path, Path]:
    return dirs.config, dirs.data, dirs.state


def _files(found: Iterable[Entry], *classes: Class) -> list[Entry]:
    """The files of these classes on the list, without the directories that hold them."""
    return [one for one in found if one.kind in (Kind.FILE, Kind.OTHER) and one.what in classes]


def _grouped(files_of: Iterable[Entry], name) -> list[Group]:
    """These files in groups. `name` gives for each what it is and the directory that is named
    with it."""
    groups: dict[tuple[str, str], list[Entry]] = {}
    for one in files_of:
        groups.setdefault(name(one), []).append(one)
    return [Group(what, Path(path), tuple(those)) for (what, path), those in groups.items()]


LOGS = "logs and working files"


def _working(found: Iterable[Entry]) -> list[Group]:
    """The logs and the working files. Those that the recorder keeps beside its recordings are
    named with the ring."""
    ring_dirs = {one.path for one in found if one.own and one.what is Class.RECORDINGS}

    def name(one: Entry) -> tuple[str, str]:
        beside = os.path.dirname(one.path)
        return (("the recorder's working files", beside) if beside in ring_dirs
                else (LOGS, one.top))

    return _grouped(_files(found, Class.WORKING), name)


def _in_place(dirs: paths.Dirs, found: Iterable[Entry]) -> list[Group]:
    """The recordings and the records where JobOS keeps them, and whatever recording is elsewhere in
    the data directory."""
    ours = {one.path for one in found if one.own and one.what is Class.RECORDINGS}
    there: dict[str, list[Entry]] = {}
    for one in _files(found, Class.RECORDINGS, Class.RECORDS):
        if (one.what is Class.RECORDS or one.top == str(dirs.data)
                or os.path.dirname(one.path) in ours):
            there.setdefault(one.top, []).append(one)
    return [Group(_and(f"the {what.value}" for what in (Class.RECORDINGS, Class.RECORDS)
                       if any(one.what is what for one in those)), Path(top), tuple(those))
            for top, those in there.items()]


def _elsewhere(dirs: paths.Dirs, found: Iterable[Entry], ring_: Ring) -> list[Group]:
    """The recordings in the two other directories. The recorder's settings had put the ring there,
    or have it there now."""
    in_place = {one.path for group in _in_place(dirs, found) for one in group.files}

    def name(one: Entry) -> tuple[str, str]:
        beside = os.path.dirname(one.path)
        if beside == str(ring_.place):
            return "the recorder's recordings", beside
        first = Path(one.path).relative_to(one.top).parts[0]
        among = "logs" if one.top == str(dirs.state) else "settings"
        return (f"recordings among the {among}",
                one.top if beside == one.top else os.path.join(one.top, first))

    return _grouped((one for one in _files(found, Class.RECORDINGS) if one.path not in in_place),
                    name)


def _others(found: Iterable[Entry]) -> list[str]:
    """What is in the three directories and not JobOS's, in one line for each directory of JobOS
    that holds something of the kind. A directory that is not JobOS's is named, and not what is in
    it."""
    ours, there = {one.path for one in found if one.own}, {}
    for one in found:
        above, name = os.path.split(one.path)
        if one.what is Class.UNKNOWN and above in ours:
            there.setdefault(above, []).append(name)
    said = [f"{_named(names)} in {above}" for above, names in there.items()]
    more = len(said) - NAMED
    return [*said[:NAMED], *([f"more in {more} other directories of JobOS"] if more > 0 else [])]


NAMED = 20
"""How many things in one directory are named. A home can be a directory that other programs fill as
well."""


def _named(names: list[str]) -> str:
    more = len(names) - NAMED
    return _and([*names[:NAMED], *([f"{more} more"] if more > 0 else [])])


NOT_FOLLOWED = "What a link leads to is not removed, because other things of yours can be there."

STAYS_A_LINK = ("The link stays. What it leads to is in one of JobOS's directories, and this plan "
                "names it there.")

LEADS_ABOVE = ("The link stays, and so does what it leads to, but for what this plan removes from "
               "JobOS's directories there.")

LEADS_NOWHERE = "The link stays. Nothing is at that place."


def _behind(dirs: paths.Dirs, link: Entry) -> str:
    """What becomes of what a link leads to, as a sentence of the plan. What is in one of the three
    directories has an entry of its own there."""
    if not os.path.lexists(link.leads_to):
        return LEADS_NOWHERE
    three = [one for one in _three(dirs) if not own_files.is_link(one)]
    if any(_inside(Path(link.leads_to), one) for one in three):
        return STAYS_A_LINK
    return LEADS_ABOVE if any(_inside(one, Path(link.leads_to)) for one in three) else NOT_FOLLOWED


def _about_links(dirs: paths.Dirs, found: Iterable[Entry]) -> list[str]:
    """What there is to say of the links in JobOS's directories, and of one in the place of such a
    directory: JobOS makes none, so each is a person's."""
    links = [one for one in found if one.what is Class.LINK]
    said = [f"{one.path} is a link to {one.leads_to}. {_behind(dirs, one)}"
            for one in links[:NAMED]]
    more = len(links) - NAMED
    return [*said, *([f"{more} more links are in JobOS's directories, and stay as well."]
                     if more > 0 else [])]


def _link_in_the_way(dirs: paths.Dirs, places: Iterable[Path]) -> str:
    """The first link that stands in one of these places, or on the way to one from the nearest of
    the three directories. Empty where none does. What works on a file replaces a link in its
    place, or writes into what the link leads to."""
    for place in places:
        for path in (place, *place.parents):
            if own_files.is_link(path):
                return str(path)
            if path in _three(dirs):
                break
    return ""


def _for_deletions(dirs: paths.Dirs) -> list[Path]:
    """What is written where a deletion goes on, beside the recordings (`deletions.clear`)."""
    return [deletions.deletions_file(dirs), dirs.state / "deletions" / "recorder.lock",
            client_run.uploaded_file(dirs)]


def _not_used(dirs: paths.Dirs, unused: str) -> str:
    return (f"Nothing on {LIST} goes on, because {deletions.deletions_file(dirs)} cannot be used: "
            f"{unused}. No server is asked for a deletion on it, and no recording is delivered any "
            "more, because one that you had deleted can be among them.")


def _not_carried_out(blocked: str) -> list[str]:
    return [f"No deletion goes on, because {blocked}. What is still here of the recordings that "
            "one was for stays with the others."]


def _unread(found: Iterable[Entry]) -> list[str]:
    """What there is to say of a place that the system does not let this command look at."""
    return [f"What is in {one.path} is not known, because it cannot be read: {one.error}. It is "
            "left." for one in found if one.error]


def _size(found: Iterable[Path | str]) -> int:
    """How many bytes these files hold, a link for itself."""
    total = 0
    for path in found:
        with contextlib.suppress(OSError):
            total += os.lstat(path).st_size
    return total


def _inside(path: Path, directory: Path) -> bool:
    """Whether `path` is `directory` or lies below it, however the two are written."""
    return Path(os.path.realpath(path)).is_relative_to(os.path.realpath(directory))


def _as_itself(path: Path) -> str:
    """Where `path` is, however it is written. If it is a link, this is where the link is."""
    return os.path.join(os.path.realpath(path.parent), path.name)


def _passes(dirs: paths.Dirs) -> Path:
    """What the passes of installed packages keep. It is theirs (`docs/passes.md`)."""
    return dirs.data / "passes"


def _recorder_settings(dirs: paths.Dirs) -> dict | None:
    """The recorder's settings. None where there is a file that does not hold any, or where it
    cannot be told whether there is one (`_out_of_reach`)."""
    path = dirs.config / "recorder.json"
    if _out_of_reach(path):
        return None
    try:
        found = files.read_json(path, default={} if not os.path.lexists(path) else None)
    except OSError:
        return None
    return found if isinstance(found, dict) else None


def _out_of_reach(path: Path) -> str:
    """Why nobody can tell now what is at a path, as the end of a sentence: it or a directory above
    it is a link that leads to nothing, such as one to a disk that was taken away. Empty where none
    does."""
    there = _nearest(path)
    return ("" if os.path.exists(there) else
            f"{there} is a link to {os.path.realpath(there)}, and nothing is found there")


def _nearest(path: Path) -> Path:
    """What is there of a path: itself, or the nearest directory above it. A link that leads to
    nothing is there."""
    return next(one for one in (path, *path.parents) if os.path.lexists(one))


def _moved(settings: dict | None) -> dict[str, Path]:
    """Where the recorder's settings have it keep its files, for each key that names a place. A
    path that is not whole is left out: it is meant from the directory in which the recorder was
    started, which nobody can tell now (`_unknown_places`)."""
    settings = settings or {}
    return {key: Path(settings[key]) for key in ("root", "state_dir", "status_path", "log_path")
            if isinstance(settings.get(key), str) and os.path.isabs(settings[key])}


def _ring(dirs: paths.Dirs, settings: dict | None, found: Iterable[Entry]) -> Ring:
    """Where the ring is, and what is in it where that is outside the three directories.

    Whoever works on the ring takes what has the name of a recording for one, also behind a link,
    and replaces the files beside them. So its place is not known where a link is on the way to it,
    in the place of one of its files, or among what was set aside, which is worked on with it. On
    the way is a link in one of the three directories or in the place of one. Whatever is above
    them is how the person has laid out the disk. Nor can anybody work on a ring that is not there,
    because it is on a disk that is not attached now."""
    if settings is None:
        try:
            whole = pairing.ring_dir(dirs).is_absolute()
        except OSError:
            whole = False       # as for everybody else who asks for the ring
        return Ring(None, f"its settings in {dirs.config / 'recorder.json'} cannot be read", whole)
    named = settings.get("root", str(dirs.data / "ring"))
    if not isinstance(named, str) or not os.path.isabs(named):
        told = named if named and isinstance(named, str) else json.dumps(named)
        return Ring(None, f"its settings name {told} as `root`, which is not a whole path",
                    whole=False)
    place, aside, three = Path(named), client_run.set_aside_dir(dirs), _three(dirs)
    ours = {_as_itself(directory) for directory in three}
    way = [place, *(at for at in place.parents if _as_itself(at) in ours
                    or any(_inside(at.parent, directory) for directory in three)),
           *(at for at in (aside, *aside.parents) if at.is_relative_to(dirs.data))]
    beside = [] if any(_inside(place, directory) for directory in three) else _outside(place)
    links = [str(path) for path in way if own_files.is_link(path)]
    links += [one.path for one in (*found, *beside) if one.kind is Kind.LINK and (
        one.instead is not None and os.path.dirname(one.path) == str(place)
        or Path(one.path).is_relative_to(aside))]
    if links:
        real = os.path.realpath(place)
        return Ring(None, f"{links[0]} is a link", behind=place, listed=any(
            one.kind is Kind.DIRECTORY and os.path.realpath(one.path) == real for one in found))
    if "root" in settings and not place.is_dir():
        return Ring(None, "that directory is not there", behind=place)
    return Ring(place, outside=tuple(one for one in beside if one.what is Class.RECORDINGS))


def _outside(place: Path) -> list[Entry]:
    """What a ring outside the three directories holds under the names of a ring: its recordings,
    and the links that have such a name."""
    try:
        names = sorted(os.listdir(place))
    except (FileNotFoundError, NotADirectoryError):
        return []
    found = []
    for name in names:
        path, recording = str(place / name), ring.parse_name(name) is not None
        if own_files.is_link(path):
            if recording or name in RING_FILES:
                found.append(Entry(path, Kind.LINK, Class.LINK, str(place),
                                   instead=Class.RECORDINGS))
        elif recording and os.path.isfile(path):
            found.append(Entry(path, Kind.FILE, Class.RECORDINGS, str(place), _size([path])))
    return found


def _unknown_places(settings: dict | None, ring_: Ring) -> list[str]:
    """What there is to say of the places that the recorder's settings do not tell, or at which a
    link keeps this command away. Recordings in the three directories are on the list whatever the
    settings say."""
    nothing = "no deletion goes on."
    said = [] if ring_.place else [
        f"Where the recorder keeps its recordings is not known, because {ring_.why}. Recordings "
        "outside JobOS's directories are not counted or deleted, nothing is delivered, and "
        f"{nothing}" if ring_.behind is None else
        f"The recordings in {ring_.behind} are not "
        f"{'delivered' if ring_.listed else 'counted, delivered or deleted'}, because "
        f"{ring_.why}, and {nothing}"]
    return said + [
        f"The recorder's settings name {settings[key]} as `{key}`, which is not a whole path. "
        "JobOS cannot tell where that is and leaves what is there."
        for key in ("state_dir", "status_path", "log_path")
        if settings and isinstance(settings.get(key), str) and settings[key]
        and not os.path.isabs(settings[key])]


def _moved_files(settings: dict | None, dirs: paths.Dirs) -> list[str]:
    """What there is to say of the files that the recorder's settings have it write outside the
    three directories, beside its recordings. A setting says where a file is, and not whose it
    is."""
    moved = _moved(settings)
    found = _by_name(moved["root"], RING_FILES) if "root" in moved else []
    if "state_dir" in moved:
        found += _by_name(moved["state_dir"], CAPTURE_FILES)
    for key in ("status_path", "log_path"):
        if key in moved:
            found += _by_name(moved[key].parent, (moved[key].name,))
    there = [str(path) for path in dict.fromkeys(found)
             if not any(_inside(path.parent, directory) for directory in _three(dirs))]
    if not there:
        return []
    return ["The recorder's settings name places outside JobOS's directories. What it wrote there "
            f"stays, because a file of yours can have the name: {_and(there)}."]


def _by_name(directory: Path, names: Iterable[str]) -> list[Path]:
    """The files in `directory` that have one of these names, each with what a program left beside
    it that was ended while it wrote it."""
    try:
        there = sorted(os.listdir(directory))
    except OSError:
        return []
    return [directory / name for name in there
            if any(name == known or (name.startswith(known)
                                     and _UNFINISHED.fullmatch(name, len(known)))
                   for known in names)]


def _sockets() -> list[Path]:
    """The sockets of recorders that were killed. One whose process is there is in use, by the
    recorder of whichever home."""
    where = os.environ.get("XDG_RUNTIME_DIR")
    if not where or not autostart._system().startswith("linux"):
        return []
    return [path for path in _readable(Path(where), _SOCKET)
            if _of_this_account(path, stat.S_ISSOCK)
            and not running.alive(int(_SOCKET.fullmatch(path.name)[1]))]


def _made_to_play() -> list[Path]:
    """The copies of recordings that a server made to be played and that are still there."""
    return [path for path in _readable(Path(tempfile.gettempdir()), _TO_PLAY)
            if _of_this_account(path, stat.S_ISREG)]


SCREENS = "jobos-screens"
"""The directory of the pictures that agents looked at, in the temporary directory."""


def _screens() -> list[Path]:
    """The directories of the pictures that agents looked at. The one that holds them all is the
    last. One whose name the plugin would not write is a person's, and what is in it stays.

    Other accounts can write to the temporary directory, and a directory or a link of that name
    which one of them made could lead to any place."""
    top = Path(tempfile.gettempdir()) / SCREENS
    if not _of_this_account(top, stat.S_ISDIR):
        return []
    return [*(path for path in _readable(top, _PICTURES_OF)
              if _of_this_account(path, stat.S_ISDIR)), top]


def _looked_at() -> list[Path]:
    """The pictures of recorded screens that agents looked at, in the directories of `_screens`."""
    return [path for directory in _screens() for path in _readable(directory, _PICTURE)
            if _of_this_account(path, stat.S_ISREG)]


def _of_this_account(path: Path, kind) -> bool:
    """Whether what is at `path` itself, and not what a link there leads to, is of this `kind`, a
    question of the module `stat`, and belongs to this account."""
    try:
        found = os.lstat(path)
    except OSError:
        return False
    return (kind(found.st_mode) and not own_files.is_link(path)
            and (os.name != "posix" or found.st_uid == os.getuid()))


def _about_files(found: Iterable[Entry]) -> list[Thing]:
    """The logs and working files of this home, by the directory that holds them."""
    return sorted((group.thing for group in _working(found)), key=lambda thing: thing.what != LOGS)


def _about_sockets() -> list[Thing]:
    sockets = _sockets()
    return [Thing("what a recorder that was killed has left", sockets[0].parent)] if sockets else []


def _about_temporary() -> list[Thing]:
    """What JobOS has left in the temporary directory, for whichever home."""
    here, played, seen = Path(tempfile.gettempdir()), _made_to_play(), _looked_at()
    return [*([Thing("copies of recordings that were made to be played", here, _size(played))]
              if played else []),
            *([Thing("pictures of the recorded screen that an agent looked at", here / SCREENS,
                     _size(seen), "pictures that an agent looked at")] if seen else [])]


def _set_aside(dirs: paths.Dirs) -> list[tuple[Path, ring.Segment]]:
    """The recordings of earlier pairings that no server has, each with its directory."""
    try:
        directories = [path for path in client_run.set_aside_dir(dirs).iterdir()
                       if path.is_dir()]
    except OSError:
        return []
    return [(directory, segment) for directory in directories
            for segment in ring.list_segments(directory)]


def _data(found: Iterable[Entry], ring_: Ring, lasting: Group | None) -> tuple[str, ...]:
    """Which of the recordings, the records and the settings are on this computer: what the second
    question names, and what its yes deletes. Those in a ring outside the three directories are
    named with their number and their place. The pairing and the reader's switch go with the
    pairing, and are none of the settings."""
    outside = len(ring_.outside)
    return (*(["the recordings"] if _files(found, Class.RECORDINGS) else []),
            *([f"the {_recordings(outside)} in {ring_.place}"] if outside else []),
            *([LIST] if lasting else []),
            *(f"the {what.value}" for what in (Class.RECORDS, Class.SETTINGS)
              if _files(found, what)))


@dataclass(frozen=True)
class Undelivered:
    """Recordings that no server has and that nobody will deliver."""

    whose: str
    """What there is to say of them between their number and `that no server has`."""
    path: Path
    """The directory in which they are."""
    sizes: dict[Path, int]
    """How many bytes each holds."""

    def thing(self, only: Iterable[Path] | None = None) -> Thing:
        """All of them as the plan names them, or `only` these."""
        named = list(self.sizes if only is None else only)
        return Thing(f"{_recordings(len(named))}{self.whose} that no server has", self.path,
                     sum(self.sizes[one] for one in named))


def _undelivered(dirs: paths.Dirs, ring_: Ring, unsent: list[ring.Segment],
                 earlier: list[ring.Segment], but: Iterable[str] = ()) -> list[Undelivered]:
    """`unsent`, which are in the ring, and those of earlier pairings: `earlier`, which are there
    as well, and what was set aside. All of them without the paths `but`. Nothing is told of them
    where the place of the ring is not known."""
    if ring_.place is None:
        return []
    aside = client_run.set_aside_dir(dirs)
    found = [Undelivered(whose, path, {at: size for at, size in sizes if str(at) not in but})
             for whose, path, sizes in (
                 ("", ring_.place, [(ring_.place / one.name, one.size) for one in unsent]),
                 (" of an earlier pairing", ring_.place, [
                     (ring_.place / one.name, one.size) for one in earlier]),
                 (" of an earlier pairing", aside, [
                     (at / one.name, one.size) for at, one in _set_aside(dirs)]))]
    return [one for one in found if one.sizes]


def _recorded(dirs: paths.Dirs, found: Iterable[Entry], ring_: Ring) -> list[Group]:
    """The recordings and the records, wherever they are."""
    outside = [Group("the recorder's recordings", ring_.place, ring_.outside)]
    return [*_in_place(dirs, found), *(outside if ring_.outside else []),
            *_elsewhere(dirs, found, ring_)]


def _settings(found: Iterable[Entry]) -> list[Group]:
    return _grouped(_files(found, Class.SETTINGS), lambda one: ("the settings", one.top))


LIST = "the list of what you asked to be deleted"


def _is_the_list(dirs: paths.Dirs, one: Entry) -> bool:
    """Whether a file on the list of files is the one that holds the deletions."""
    path = deletions.deletions_file(dirs)
    return one.path.endswith(path.name) and _inside(Path(one.path), path)


def _list_that_stays(dirs: paths.Dirs, found: Iterable[Entry], ring_: Ring) -> Group | None:
    """The list of the deletions, as long as something that one of them covers is on this computer.

    It is a working file, and goes as one where nothing is left of any. Else it stays with the
    recordings: no JobOS that is installed later may deliver what the person has had deleted, and
    the list keeps it from that and has it go on with the deletion. One that cannot be used stays:
    what it covers cannot be told."""
    those = tuple(one for one in _files(found, Class.WORKING) if _is_the_list(dirs, one))
    noted, unused = _deletions(dirs)
    if not those or not (unused or _of_what_is_here(dirs, noted, ring_)):
        return None
    keeps = ("cannot be used and keeps a JobOS installed later from delivering anything" if unused
             else "keeps a JobOS installed later from delivering it")
    return Group(f"{LIST}, which {keeps}", Path(those[0].top), those)


def _without(found: Iterable[Entry], group: Group | None) -> list[Entry]:
    but = {one.path for one in group.files} if group else set()
    return [one for one in found if one.path not in but]


def _kept(dirs: paths.Dirs, found: Iterable[Entry], ring_: Ring,
          undelivered: Iterable[Undelivered],
          lasting: Group | None) -> list[tuple[Thing, Group | None]]:
    """What stays unless the person says otherwise, each with its files. What is a part of
    something that is named already has none. `lasting` is the list of deletions where it stays."""
    passes = _grouped(_files(found, Class.PASSES), lambda one: (
        "what the passes of installed packages keep", str(_passes(dirs))))
    parts = [one.thing() for one in undelivered]
    return [*((group.thing, group) for group in _recorded(dirs, found, ring_)),
            *((replace(part, what=f"among them {part.what}"), None) for part in parts),
            *((group.thing, group) for group in (
                *([lasting] if lasting else []), *_settings(found), *passes))]


# -- the tool, and what was never JobOS's ------------------------------------------------------

def _prefix() -> Path:
    """The environment of the Python that runs this command."""
    return Path(sys.prefix)


def _package() -> Path:
    """The directory of the JobOS that this Python has loaded."""
    return Path(__file__).parent


def _tool(dirs: paths.Dirs, settings: dict | None) -> Tool:
    """The installed JobOS, and whether uv is to remove it.

    uv keeps a receipt of a tool in the tool's environment, which is that of the Python that runs
    the tool. A JobOS that runs from a directory of its source has none. In the environment of
    another tool of uv's, JobOS is a package beside that one. And uv can keep its tools at another
    place now than when it installed this one. So uv is asked for its place too.

    uv removes the environment with all that is in it. So nothing that JobOS keeps may be there.
    """
    directory = _prefix()
    try:
        import tomllib      # which nothing else here needs
        with open(directory / "uv-receipt.toml", "rb") as file:
            named = [str(one["name"]) for one in tomllib.load(file)["tool"]["requirements"]]
    except Exception:
        # No receipt, one that is damaged, or one that another uv writes in another form.
        return Tool(directory, stays=f"JobOS runs from {directory}, which is no tool of uv's.")
    uv = tuple(program("uv") or ())
    tool = Tool(directory, uv, tuple(sorted(name for name in named if name != TOOL)))
    if TOOL not in named:
        return replace(tool, stays=f"uv's receipt in {directory} does not name JobOS.")
    stays = _not_the_tools(directory) or _in_one_another(directory, dirs, settings)
    return replace(tool, stays=stays) if stays else _as_uv_says(tool)


def _not_the_tools(directory: Path) -> str:
    """Why this JobOS is not the tool's own copy: the tool's Python loads whichever it finds
    first."""
    package = _package()
    return "" if _inside(package, directory) else (
        f"uv keeps JobOS as a tool in {directory}, and the JobOS that runs is another one, in "
        f"{package.parent}.")


def _in_one_another(directory: Path, dirs: paths.Dirs, settings: dict | None) -> str:
    """Why uv would take with the tool what JobOS keeps, or would work in one of JobOS's
    directories."""
    three = _three(dirs)
    for place in dict.fromkeys([*three, *_moved(settings).values()]):
        within, around = _inside(place, directory), place in three and _inside(directory, place)
        if within or around:
            how = ("is that directory" if within and around else
                   "is in it" if within else "is around it")
            return (f"uv keeps JobOS as a tool in {directory}, and {place}, which JobOS uses, "
                    f"{how}.")
    return ""


def _as_uv_says(tool: Tool) -> Tool:
    """The tool, which stays where the uv that was found would not remove it: it is there no more,
    it does not answer, or it keeps its tools elsewhere."""
    keeps = "uv keeps JobOS as a tool, and "
    if not (tool.uv and os.path.exists(tool.uv[0])):
        return replace(tool, stays=f"{keeps}`uv` was not found.", waits="Once uv is there again")
    try:
        tools = _last_line(_do("uv", "tool", "dir", start=tool.uv))
    except Refused as error:
        return replace(tool, stays=f"{keeps}{str(error).rstrip('.')}.", waits="Once uv works again")
    if tools and hermes._same(Path(tools, TOOL), tool.directory):
        return tool
    return replace(tool, stays=f"JobOS runs from {tool.directory}, and uv keeps its tools in "
                               f"{tools or 'a place that it did not name'}.")


def _tool_stays(tool: Tool) -> str:
    """What the person reads of a tool that uv does not remove."""
    then = f" {tool.waits}, `{_uninstall(tool)}` removes it." if tool.waits else ""
    return f"{tool.stays} It is left as it is.{then}"


def _foreign(settings: dict | None, roles: Iterable[Role], tool: Tool) -> tuple[str, ...]:
    """What is on this computer and is not JobOS's to remove, though JobOS works with it."""
    said = [name for name in ("uv", "ffmpeg") if program(name)]
    if program("hermes"):
        said.append("Hermes")
    if program("chrome-use"):
        said.append("chrome-use")
    if _lingers(roles):
        said.append("the lingering of this account")
    return tuple(said)


def _system_keeps(dirs: paths.Dirs, settings: dict | None,
                  roles: Iterable[Role]) -> list[tuple[str, str]]:
    """What the system has noted of JobOS and goes on keeping, or may go on keeping."""
    system, started = autostart._system(), [role for role in roles if role.entry]
    said = []
    if system.startswith("linux"):
        for role in started:
            said.append((
                f"the journal of the {role.noun}",
                f"What the {role.noun} printed is in the journal, for as long as the system keeps "
                f"it: `journalctl --user -u {autostart._way(role.name).unit}`."))
        asked = [dirs.state,
                 *(path for key, path in _moved(settings).items() if key == "state_dir")]
        if any((directory / "portal-token").exists() for directory in asked):
            said.append((
                "the desktop's note that JobOS may record the screen",
                "The desktop has noted that JobOS may record the screen. Where its settings list "
                "such permissions, it is taken back there."))
    elif system == "darwin" and started:
        said.append((
            "rows of JobOS in System Settings",
            "System Settings can go on listing JobOS under General, Login Items. There a row is "
            "selected and removed with the minus sign."))
    return said


def _lingers(roles: Iterable[Role]) -> bool:
    """Whether systemd keeps the programs of this account running when the person logs out, which
    `jobos server autostart on` advises."""
    if (not autostart._system().startswith("linux")
            or not any(role.name == "server" and role.entry for role in roles)):
        return False
    try:
        said = autostart._ask("loginctl", "show-user", str(autostart._uid()), "-p", "Linger",
                              "--value").stdout
    except autostart.Failed:
        return False
    return said.strip().removeprefix("Linger=") == "yes"


def _computers(dirs: paths.Dirs, runs: bool | None) -> tuple[list[dict] | None, list[str]]:
    """The computers that are paired with the server of this home or were, as its records have
    them. None, and the sentence that says why, where the records are not read. `runs` is whether
    the server does.

    The records are read as they are. The server's own way of opening them brings an older form up
    to date, and before the person has said yes nothing may change. SQLite makes files beside
    records that it only reads as well, unless it is told that nobody writes them. So they are
    opened only where that is so: no server of this home runs, and none was ended before it had
    put everything into them, which a log beside them tells.
    """
    records = server_run.store_path(dirs)
    if not records.is_file():
        return [], []
    logs = [path for path in (records.with_name(records.name + end) for end in ("-wal", "-journal"))
            if os.path.lexists(path)]
    if runs is not False:
        why = "its records are not read while it can be writing them"
    elif logs:
        why = f"it was ended before it had put everything into its records, as {logs[0]} says"
    else:
        try:
            with contextlib.closing(sqlite3.connect(
                    f"{records.absolute().as_uri()}?immutable=1", uri=True)) as db:
                db.row_factory = sqlite3.Row
                return [dict(row) for row in db.execute(
                    "SELECT * FROM clients ORDER BY created_at")], []
        except sqlite3.Error as error:
            return None, [
                f"Which computers are paired with this server could not be read: {error}."]
    return None, [f"Whether other computers are paired with this server is not told here: {why}. "
                  f"`{_jobos('server', 'clients')}` lists each one that is. It goes on recording "
                  "and can no longer deliver, and `jobos client leave` there ends that."]


def _still_paired(computers: Iterable[dict], known: pairing.Pairing | None) -> list[str]:
    """What there is to say of the computers whose pairing with the server of this home is in
    force. This computer is none of them: it leaves."""
    names = [f"{row['name']} ({row['job']})" for row in computers
             if row.get("revoked_at") is None and row.get("left_at") is None
             and (known is None or row["id"] != known.client)]
    if not names:
        return []
    return [f"{'A computer is' if len(names) == 1 else f'{len(names)} computers are'} still paired "
            f"with this server: {_and(names)}. {'It goes' if len(names) == 1 else 'They go'} on "
            "recording and can no longer deliver. `jobos client leave` there ends that."]


# -- what the person reads and answers ---------------------------------------------------------

NOTHING = "Nothing was removed."


def add_parser(commands: argparse._SubParsersAction) -> None:
    """Register `jobos uninstall`."""
    parser = commands.add_parser(
        "uninstall", help="remove JobOS from this computer, and say what stays",
        description="Shows what JobOS has put on this computer, asks whether it is to be removed, "
                    "and asks a second time whether the recordings, the records and the settings "
                    "are to be deleted as well. Without a yes to that they stay.")
    parser.add_argument("--delete-data", action="store_true",
                        help="delete the recordings, the records and the settings as well, "
                             "without the second question")
    parser.add_argument("--yes", action="store_true",
                        help="remove JobOS without the first question")
    parser.add_argument("--keep-tool", action="store_true",
                        help="leave the installed tool `jobos` itself")
    parser.set_defaults(run=_command)


def _command(args: argparse.Namespace) -> int:
    terminal = Terminal()
    if os.environ.get("JOBOS_HOME"):
        # The lines that a person is given name the home, and can be typed in another directory,
        # from which a path that is not whole leads elsewhere.
        os.environ["JOBOS_HOME"] = str(Path(os.environ["JOBOS_HOME"]).expanduser().absolute())
    try:
        plan = look(paths.dirs())
        for line in _told(plan, args.delete_data, args.keep_tool):
            terminal.say(line)
        if not plan.set_up and not _tool_goes(plan, args.keep_tool):
            return 0
        if not args.yes and not _agrees(terminal, _first_question(
                plan, args.delete_data, args.keep_tool)):
            if terminal.interactive():
                terminal.say(NOTHING)
            else:
                print("jobos: nobody is there to be asked, so nothing was removed. `--yes` "
                      "removes JobOS without the question, and `--delete-data` deletes the "
                      "recordings, the records and the settings as well.", file=sys.stderr)
            return 1
        delete = args.delete_data or bool(plan.data) and _agrees(
            terminal, f"Delete {_and(plan.data)} as well? It cannot be undone.")
    except KeyboardInterrupt as pressed:
        # Neither the look nor a question has changed anything.
        print()
        _let_go(pressed)
        terminal.say(NOTHING)
        return 1
    return _remove(plan, delete, args.keep_tool, terminal)


def _first_question(plan: Plan, delete: bool, keep_tool: bool) -> str:
    """The question for the first yes. It names what that is for in one row: the plan has more rows
    than a terminal, and its beginning has scrolled away when the question stands. With `delete`
    there is no second question."""
    if not plan.set_up:
        return "Remove the tool?"
    names = [*(thing.name or thing.what for thing in plan.removed),
             *(["the tool"] if _tool_goes(plan, keep_tool) else []),
             *(plan.data if delete else ())]
    return f"Remove JobOS: {_and(dict.fromkeys(names))}?" if names else "Remove JobOS?"


def _agrees(terminal: Terminal, question: str) -> bool:
    """Whether the person says yes to `question`. Every other answer is a no, and so are the end
    of the input and an input that is no terminal."""
    if not terminal.interactive():
        return False
    try:
        answer = terminal.line(f"{question} [y/N]")
    except EOFError:
        print()
        return False
    return answer.lower() in ("y", "yes")


def _tool_goes(plan: Plan, keep: bool) -> bool:
    return not (keep or plan.tool.stays or plan.sharing or plan.held)


def _told(plan: Plan, delete: bool, keep_tool: bool) -> list[str]:
    """The plan as the person reads it, line by line."""
    goes = [*map(str, plan.removed)]
    if _tool_goes(plan, keep_tool):
        goes.append(str(_about_tool(plan.tool)))
    if not plan.set_up:
        said = ["JobOS is not set up on this computer: nothing of it runs or starts at login, and "
                "there are no recordings, no records and no settings of it."]
        if goes:
            said += ["The installed tool can be removed:", *map(_item, goes)]
    else:
        said = ["JobOS will be removed from this computer:", *map(_item, goes)]
        if not goes:
            said = ["Nothing of JobOS can be removed from this computer now." if plan.roles else
                    "Nothing of JobOS runs on this computer or starts at login."]
        always = [thing for thing in plan.kept if thing.path == _passes(plan.dirs)
                  or thing.what.startswith(LIST) and LIST not in plan.data]
        data = [thing for thing in plan.kept if thing not in always]
        if data:
            said += ["Deleted with it, as `--delete-data` says:" if delete
                     else "Kept, unless you say otherwise:", *(_item(str(one)) for one in data)]
        if always:
            said += ["Kept in any case:", *(_item(str(one)) for one in always)]
    if plan.others:
        said += ["Not JobOS's, and left where it is:", *map(_item, plan.others)]
    if plan.foreign:
        said.append(f"Not JobOS's to remove: {', '.join(plan.foreign)}")
    if plan.system:
        said.append(f"The system keeps: {', '.join(what for what, _ in plan.system)}")
    said += plan.notes
    if plan.tool.stays:
        said.append(_tool_stays(plan.tool))
    elif plan.sharing:
        said += [f"This stays for {plan.sharing}:",
                 *(_item(str(one)) for one in (*plan.shared, _about_tool(plan.tool)))]
    return said


def _about_tool(tool: Tool) -> Thing:
    beside = f" with {_and(tool.beside)}, installed beside it" if tool.beside else ""
    by_hand = ", with a line that you run at the end" if autostart._system() == "win32" else ""
    return Thing(f"JobOS itself, the tool `{TOOL}` of uv{beside}{by_hand}", tool.directory,
                 _size(os.path.join(at, name) for at, _, names in os.walk(tool.directory)
                       for name in names))


# -- the removal ---------------------------------------------------------------------------------


def _remove(plan: Plan, delete: bool, keep_tool: bool, terminal: Terminal) -> int:
    """Remove what `plan` names. Returns the status of the command."""
    terminal.say("Nothing was removed: this JobOS only shows what it would remove.")
    return 1


def _let_go(pressed: KeyboardInterrupt) -> None:
    """Drop what was at work when the person pressed Ctrl-C, without a word of Python's about it. An
    answer of a server that Python had begun to read is an object without its file then, and Python
    prints a traceback where such a one goes."""
    told = sys.unraisablehook
    sys.unraisablehook = lambda _: None
    try:
        traceback.clear_frames(pressed.__traceback__)
    finally:
        sys.unraisablehook = told


def _uninstall(tool: Tool) -> str:
    """The line with which a person has uv remove the tool. It names the uv that was found, if one
    was: a terminal can find another one, or none."""
    called = "uv" if not tool.uv else (
        "& " + _in_quotes(tool.uv[0]) if autostart._system() == "win32" else _quoted(*tool.uv))
    return f"{called} tool uninstall {TOOL}"


def _item(text: str) -> str:
    """`text` as an item below a heading. In a terminal it is broken between two words and goes on
    farther in. What stands between backticks is there to be copied and stays in one row."""
    if not sys.stdout.isatty():
        return f"  {text}"
    whole = re.sub("`[^`]*`", lambda found: found[0].replace(" ", "\0"), text)
    room = max(20, shutil.get_terminal_size().columns - 1)
    return textwrap.fill(whole, room, initial_indent="  ", subsequent_indent="    ",
                         break_long_words=False, break_on_hyphens=False).replace("\0", " ")


def _why(error: Exception) -> str:
    """What the person is told of an error, without a full stop: the path that the system refused
    and its own words, where there is a path."""
    refused = paths.refused(error) if isinstance(error, OSError) else None
    return str(refused or getattr(error, "strerror", None) or error).rstrip(".")


def _entry_by_hand(name: str, path: Path | None) -> str:
    """How a person removes an entry for a start at login, as a sentence: a unit of systemd or an
    agent of launchd with its file, or a value of the registry, which has none."""
    if path is None:
        return ("In PowerShell, `Remove-ItemProperty -Path 'HKCU:\\" + autostart.RUN_KEY
                + f"' -Name '{name}'` removes it.")
    stops = (f"launchctl bootout gui/{autostart._uid()}/{name}" if autostart._system() == "darwin"
             else f"systemctl --user disable --now {name}")
    return f"`{stops}` and then `{_by_hand(path)}` remove it."


def _by_hand(*found: Path, whole: bool = False) -> str:
    """The command that removes these files, or with `whole` directories with all that is in them.
    On Windows there is none for a directory: nobody has seen yet what PowerShell does there with a
    junction in it."""
    if autostart._system() == "win32":
        quoted = ", ".join(_in_quotes(str(path)) for path in found)
        return "" if whole else f"Remove-Item -Force -LiteralPath {quoted}"
    ends = "-- " if any(str(path).startswith("-") for path in found) else ""
    return f"rm {'-r ' if whole else ''}{ends}{_quoted(*map(str, found))}"
