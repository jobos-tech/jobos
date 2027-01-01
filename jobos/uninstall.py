"""`jobos uninstall`: take JobOS off this computer, and say what stays.

The command looks first. `look` finds what JobOS has put on this computer, changes nothing, and
returns it as a plan in three groups: what is removed, what is kept unless the person says
otherwise, and what was never JobOS's. The command prints the plan and asks twice, once about the
removal and once about the data. Nothing but a yes to the second question, or `--delete-data`,
removes a recording, a record or a setting.

A JobOS is known by its home, the three directories of `paths.dirs`. A second copy on the account
has a home and entries for a start at login of its own, and shares the rest with the first: the
tool, on a Mac the helper application, the temporary directory and the reader's session in the
browser. What is shared stays as long as another home has an entry or a role that runs
(`_sharing`).

Two JobOS, each with a Python of its own, can also have one home. The role whose entry starts the
other one is that one's (`update._other`), and the home is in use by it: with such a role the plan
names what this JobOS alone has, which are the roles of its own, its entries in AI agents and the
tool, and all the rest stays, whatever the person says (`_plan_beside`). That removal has its own
few steps (`_remove_beside`), so none that ends a pairing or removes a file can come into it.

What goes from the three directories is what JobOS itself writes there, by the names and forms of
names in the table of `jobos.own_files`. One list of what is there (`own_files.walk`) is what the
plan, the second question, the removal, the summary and the lines for the hand are made from. A
file that the table does not know and a link are the person's: they are named, and stay. A
directory goes when JobOS has made it and nothing is in it any more.

What lies outside the three directories is known by its name as well. Every such name stands in a
list below, and a name with a part that changes is matched as a whole by the form in which JobOS
writes it, so that no file of the person's is taken for one of JobOS's. Of the places that the
recorder's settings name there, only the recordings in its ring are removed. The entries in the
settings of AI agents are known by the list that `jobos.connect` keeps of them, and that module
takes them out.

The removal (`_remove`) takes its steps in an order in which each still finds what it needs. A step
that fails is noted and ends nothing by itself, but what depends on it is not done. One dependency
is for the person's data: as long as a role of this home runs, or what starts it at login is there,
everything that the role uses stays, which are the three directories, for the recorder the helper
application of a Mac, and the tool.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import io
import json
import os
import plistlib
import re
import shlex
import shutil
import signal
import socket
import sqlite3
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import traceback
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Iterable, Iterator
from urllib.parse import urlsplit

from jobos import (about, app_control, autostart, connect, files, hermes, own_files, paths,
                   programs, ring, words)
from jobos.client import cli as client_cli
from jobos.client import (deletions, describe, front_log, icon, icon_windows, leaving, pairing,
                          plasma, private_mac)
from jobos.client import run as client_run
from jobos.client.api import NOT_TOLD, Api, Refused as ServerRefused, Unreachable
from jobos.client.reader import browser
from jobos.client.reader import run as reader_run
from jobos.client.recorder import gnome_extension, macos, macos_build, macos_sign
from jobos.client.uploader import Pass
from jobos.own_files import Class, Entry, Kind
from jobos.server import engines, live_hearing
from jobos.server import run as server_run
from jobos.server import running
from jobos.setup import Terminal

ROLES = ("client", "server")
"""In the order in which they are named and ended: the recorder delivers to a server that may run
on this computer."""

_NOUN = {"server": "server", "client": "recorder", "icon": "icon"}

TOOL = "jobos"
"""The name under which uv keeps JobOS as a tool."""

GONE = "JobOS is removed from this computer. What stays is listed above."
"""The last line, once uv has removed the tool."""

SHELL = "/bin/sh"
"""The shell that says it (`_become`)."""

ASK_SECONDS = 60
"""How long a program that is asked something may take to answer."""

GONE_SECONDS = 10
"""How long a role that has been ended is looked for before it counts as one that still runs. A
server is told to have ended by its state file, which it removes some moments before its process
ends."""


# -- the names of what lies outside the three directories ------------------------------------

RING_FILES = ("status.json", "tracks.json", "recorder.lock")
"""What the recorder keeps beside the recordings: how it does, how much sound each side of a
recording has, and the file of its lock."""

CAPTURE_FILES = ("capture.json", "portal-token", "portal-tokens.json", "allow-screen.request",
                 "several-screens.json")
"""What the recorder and its capture module keep in the directory that the setting `state_dir`
names: the module's last report, the desktop's permission to go on without asking, a request to ask,
and since when several screens are recorded."""

FRONT_FILES = ("list.json", "now.json", "sound.json", "screens.json", "counted.json",
               "screens-told.json", "counted-told.json", "replies.json", "icon.json", "icon.lock")
"""What the recorder and its feeders keep in the directory `front` there: what is left out, what the
last look at the windows has found, what the last one at who uses the sound, what there is to say of
the screens, and since when the list counts. Behind that what the icon keeps there: what it has told
the person of these and of their replies, what it says of itself, and its lock."""

_UNFINISHED = re.compile(own_files.UNFINISHED)

_SOCKET = re.compile(r"jobos-ring-([0-9]+)\.sock")
"""Where a recorder on Wayland gives out the picture of the screen, in the directory that
`XDG_RUNTIME_DIR` names, with the number of the recorder's process."""

_TO_PLAY = re.compile(r"jobos-play-[0-9]+-[a-z0-9_]{8}\.mp4")
"""A copy of a recording that the server of an earlier JobOS made to be played, in the temporary
directory. The later ones make it in their state directory (`jobos.server.play`)."""

_ASKING = re.compile(r"tech\.jobos\.asking\.[0-9]+")
"""The lock that the helper application of a Mac holds while it asks for its permissions, in the
temporary directory, with the number of the application's program file."""

_BUILD = re.compile(r"\.jobos-build-[a-z0-9_]{8}")
"""The directory in which the helper application is built, beside its place."""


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
    """The server, the recorder or the icon of this home."""

    name: str
    runs: bool | None
    """None where that cannot be told."""
    entry: str
    """What starts it at login, by its name in the system's own tools. Empty where nothing does."""
    stays: tuple[str, ...] = ()
    """What else can start it at login and is left as it is, in sentences (`_at_login`)."""
    other: str = ""
    """The Python of another JobOS, where the entry starts that one (`_another`). The role is that
    one's then, and `entry` is empty."""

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


AWAY = "that directory is not there now, as where a disk is not attached"
"""Why nobody works on a ring that the settings name and that is not found (`Ring.why`)."""


@dataclass(frozen=True)
class Unheld:
    """Why the recorder is not ended where its recordings stay: nothing would keep it from taking
    some out of the ring at its end (`client_run.ring_kept`)."""

    why: str
    """What keeps the lock from being made, as the end of a sentence."""
    refuses: Path | None = None
    """The state directory, where that is there and no file can be made in it or removed from it.
    The pairing cannot end then either, with a recorder or without one."""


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
    own_server: bool
    """Whether the server that this computer is paired with is that of this home. What it keeps is
    then among what the plan names already."""
    waiting: tuple[deletions.Deletion, ...]
    """The deletions that a server has not carried out yet."""
    agents: tuple[dict, ...]
    """The Hermes agents that have the plugin of this home."""
    pids: frozenset[int]
    """The numbers of the processes in which the roles of this home run."""
    sessions: tuple[str, ...]
    """The reader's sessions in the person's browser that this home had, by the names under which
    `chrome-use` knows them."""
    reads: bool
    """Whether the reader of chats is on, or its session was left open (`_left_open`)."""
    sharing: str
    """For whom what all homes share stays (`_sharing`)."""
    tool: Tool
    shared: tuple[Thing, ...]
    """What another home uses as well. Without another home it is in `removed`. Where this home is
    another JobOS's too (`other`), it is all that stays for that one."""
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
    entered: connect.Entered
    """The entries of this home in the settings of AI agents (`_entered`)."""
    models: tuple[Path, ...] = ()
    """The places that a speech model of this home can have (`_places_of_models`). The settings
    name one, and can be gone when the summary is made."""
    stuck: str = ""
    """Why this command does not end the pairing, as sentences. The files stay then."""
    blocked: str = ""
    """What keeps this command from working on the list of deletions, as the end of a sentence."""
    unused: str = ""
    """Why nothing on the list of deletions goes on otherwise (`_deletions`)."""
    unheld: Unheld | None = None
    """Why the recorder is not ended, as far as a look tells (`_no_lock`)."""
    untold: tuple[str, ...] = ()
    """What keeps this command from telling whether `agents` are all, in sentences."""
    in_agents: str = ""
    """Why the plugin stays in `agents`, as sentences (`_not_taken_out`)."""
    typed: tuple[str, ...] = ()
    """The options of this run that the line to go on with repeats (`_go_on`)."""
    agreed: bool = False
    """Whether the `--delete-data` in `typed` stands for a yes to the second question."""
    built: bool = False
    """Whether the helper application is here, which JobOS has built on this Mac."""
    since: int = 0
    """From which second on what is in the ring was recorded for the pairing `known` (`_begins`).
    The note that says so can go in this run before the rest is counted (`_keep_the_ring`)."""

    @property
    def other(self) -> str:
        """For whom this home stays with all that is in it, as the end of a sentence: the JobOS
        that the entry of a role starts (`Role.other`), and the one that `jobos connect` has
        entered into an AI agent (`connect.Entered.theirs`). Empty where there is none."""
        whose: dict[Path, str] = {}     # by the directory: on Windows a role starts `pythonw.exe`
        for python in (*(role.other for role in self.roles if role.other),
                       *(entry.made["command"] for entry in self.entered.theirs)):
            whose.setdefault(Path(python).parent, f"that of {python}")
        return f"the other JobOS, {_and(whose.values())}" if whose else ""

    @property
    def waits(self) -> bool:
        """Whether something of JobOS that is here cannot go before something is put right. The
        notes say what."""
        return bool([role for role in self.roles if not role.other or role.stays]
                    or self.stuck or self.in_agents or self.entered.left)

    @property
    def held(self) -> bool:
        """Whether something that this command leaves can start a role of this home at login. The
        files stay then."""
        return any(role.stays for role in self.roles)

    @property
    def set_up(self) -> bool:
        """Whether there is anything of this home on the computer beside the tool, or may be: at
        the end of a link in the place of one of its directories, or in one that cannot be read."""
        return bool(self.removed or self.kept or self.stuck or self.held or self.other or any(
            one.error or one.kind is Kind.LINK and one.path == one.top for one in self.found))


def look(dirs: paths.Dirs, typed: tuple[str, ...] = ()) -> Plan:
    """What JobOS has put on this computer for the home `dirs`, and what becomes of it. Changes
    nothing itself. It asks `uv` and `hermes`, and what those write when they are asked is theirs.

    Raises `OSError` where one of the three directories cannot be read, or a file that says what
    waits for the server or where the recordings are. The plan would be silent about what is there,
    and a person would say yes to less than what goes.
    """
    settings = _recorder_settings(dirs)
    found = tuple(own_files.walk(dirs, _other_applications(settings)))
    ring_ = _ring(dirs, settings, found)
    listed = _processes()
    pids = _own_pids(dirs, ring_, listed)
    roles = tuple(role for role in (_role(name, dirs, ring_, pids, listed) for name in _roles())
                  if role.runs is not False or role.entry or role.stays or role.other)
    entered = _entered(dirs)
    if entered.theirs or any(role.other for role in roles):
        return _plan_beside(dirs, settings, found, ring_, roles, entered, pids, listed, typed)
    known, (noted, unused) = pairing.load(dirs), _deletions(dirs)
    waiting = tuple(one for one in noted if one.request == deletions.WAITING)
    recorder = next((role for role in roles if role.name == "client" and role.runs is not False),
                    None)
    shut, link = _no_lock(dirs), _link_in_the_way(dirs, _for_deletions(dirs))
    unheld = shut if known is not None and recorder else None
    stuck, again = _stuck(dirs, known, unheld, typed), _go_on(typed)
    blocked = f"{link} is a link" if link else shut.why if shut else ""
    held = {role.name for role in roles if role.stays}
    server = next((role for role in roles if role.name == "server"), Role("server", False, ""))
    computers, unread = _computers(dirs, server.runs)
    own_server = known is not None and _is_own_server(dirs, known, computers, found)
    serves_on = own_server and bool(stuck)
    ends = [role for role in roles
            if not (unheld and role is recorder or serves_on and role is server)]
    (agents, untold, unlisted), tool = _agents(dirs), _tool(dirs, settings)
    sharing, on = _sharing(dirs, pids, listed), reader_run.switch(dirs).on
    in_agents = _not_taken_out(dirs, agents, sharing, again)
    theirs = [(agent, *_whose_plugin(dirs, agent)) for agent in agents]
    go = [] if in_agents else [(agent, daily) for agent, another, daily in theirs if not another]
    since = _begins(dirs, known)
    unsent, earlier = _unsent(dirs, ring_, since)
    # Where no recorder runs, every recording has its end.
    unfinished = _unfinished(dirs, noted, closed=recorder is None) if ring_.place else []
    # What the person has had deleted goes with the first yes, and is not among what is kept.
    deleted = {str(one.path) for entry, those in unfinished if not (stuck or blocked)
               for one in (*those, *deletions.windows(dirs, entry, those))}
    stays = [one for one in found if one.path not in deleted]
    ringed = replace(ring_, outside=tuple(
        one for one in ring_.outside if one.path not in deleted))
    lasting = (None if ring_.place and not (blocked or unused)
               else _list_that_stays(dirs, found, ring_))
    # Where the place of the recordings is not known, none there goes with a yes either.
    asked = lasting if ring_.place or ring_.listed else None
    away = own_server and server.runs is False
    notes = _notes_that_stay(dirs, found, ring_, unsent if known and not away else ())
    says = [_serves_on(server.runs, server.entry)] if serves_on else []
    # A server that has to be started stands above the line that ends the pairing.
    first, then = ([], says) if not away else (says or _server_is_off(
        ring_, unsent, [one for one in waiting if one.of(known)], again, not held), [])
    data = () if stuck else _data(stays, ringed, asked)
    sessions = _sessions(dirs, known if on else None)
    shared = (*(() if unheld else _about_reader(dirs, on, sessions)),
              *([] if unheld or held & {"client", "icon"} else
                (*_about_application(settings), *_about_extension(), *_about_rule(dirs))),
              *([] if stuck or held else _about_temporary(agents)))
    return Plan(
        dirs, found, settings, ring_, roles, known, own_server, waiting, agents, pids,
        sessions, on or _left_open(dirs), sharing, tool,
        shared if sharing else (),
        removed=(*_about_roles(ends), *([] if "icon" in held else _about_name()),
                 *(() if stuck else _about_pairing(dirs, found, known, unsent, waiting, away)),
                 *(() if stuck or blocked or held else _about_deletions(dirs, unfinished)),
                 *_about_stale_links(name for name in _roles() if not (
                     name == "client" and unheld or name == "server" and serves_on)),
                 *_about_agents(go), *_pictures_of(agent for agent, _ in go),
                 *_about_entered(entered.goes),
                 *(() if stuck or held else
                   (*_about_files(_without(found, lasting, notes)), *_about_sockets())),
                 *(() if sharing else shared)),
        kept=() if stuck or held else tuple(thing for thing, _ in _kept(
            dirs, stays, ringed,
            _undelivered(dirs, ring_, [] if known else unsent, earlier, deleted),
            notes, lasting)),
        data=() if held else data,
        foreign=_foreign(dirs, settings, roles, agents, tool),
        others=(*_beside_the_three(dirs), *_others(found),
                *_beside_the_plugin(agent for agent, _ in go)),
        system=tuple(_system_keeps(dirs, settings, roles)),
        notes=(*first, *([] if serves_on else unread),
               *([_not_ended(unheld, recorder.runs, recorder.entry)] if unheld else []),
               *([stuck] if stuck else []),
               *(then if serves_on else _still_paired(computers or [], known)),
               *_about_entries(dirs, roles, known is not None and not stuck, again,
                               data if "--delete-data" in typed else ()),
               *entered.kept, *entered.left,
               *([in_agents] if in_agents else []), *_plugins_of_others(theirs),
               *(said for agent, _, daily in theirs for said in (
                   hermes.pictures_behind_a_link if (agent, daily) in go
                   else _pictures_stay)(agent)),
               *_pictures_elsewhere(agents), *untold,
               *unlisted, *_unknown_places(settings, ring_, any(one.here for one in noted)),
               *_moved_files(settings, dirs), *_about_links(dirs, found), *_unread(found),
               *_builds()[1],
               *([] if sharing or held & {"client", "icon"} else _allowed_still(settings)),
               # A recorder that goes on, because the same disk is away, delivers.
               *([_not_used(dirs, unused)] if unused and not (unheld and unheld.why == unused)
                 else []),
               *(_not_carried_out(blocked) if blocked and unfinished and not (stuck or held)
                 else [])),
        entered=entered, models=_places_of_models(dirs),
        stuck=stuck, blocked=blocked, unused=unused, unheld=unheld, untold=untold,
        in_agents=in_agents, typed=typed, built=_application() is not None, since=since)


def _plan_beside(dirs: paths.Dirs, settings: dict | None, found: tuple[Entry, ...], ring_: Ring,
                 roles: tuple[Role, ...], entered: connect.Entered, pids: frozenset[int],
                 listed: list[Process] | None, typed: tuple[str, ...]) -> Plan:
    """The plan for a home that is another JobOS's as well: the entry of one of its `roles` starts
    that one (`Role.other`), or one of those `entered` in AI agents does. The roles that are this
    one's go, with what starts them, and so do its entries in AI agents and the tool. All that the
    two share is named as what stays: the role of the other one, the home with the pairing and the
    data, the plugin in the Hermes agents, and what every home shares."""
    known, on, agents = pairing.load(dirs), reader_run.switch(dirs).on, hermes.known_agents(dirs)
    tool, own = _tool(dirs, settings), [role for role in roles if not role.other]
    data, there = _data(found, ring_, None), [str(one) for one in dict.fromkeys(_three(dirs))
                                              if one.exists()]
    held = [*data, *(["the pairing"] if known else [])]
    home = f"{_and(held)}, with everything else" if held else "everything"
    shared = (*_about_roles(replace(role, entry=role.other) for role in roles if role.other),
              *([Thing(f"{home} in {_and(there)}")] if there else []),
              *(Thing(f"the plugin in the Hermes agent at {one['home']}") for one in agents),
              *_about_reader(dirs, on, _sessions(dirs, known if on else None)),
              *_about_name(), *_about_application(settings), *_about_extension(),
              *_about_rule(dirs),
              *_about_temporary(agents))
    notes = [f"The {role.noun} ends with this JobOS. `{_jobos(*_switch(role.name), 'on')}` of the "
             "other one starts it again." for role in own if role.entry or role.runs is not False]
    if data and "--delete-data" in typed:
        notes.append(f"{_capital(_and(data))} are not deleted, although `--delete-data` was typed, "
                     f"because the other JobOS uses them. Its own `{_jobos('uninstall')}` asks "
                     "about them.")
    return Plan(
        dirs=dirs, found=found, settings=settings, ring=ring_, roles=roles, known=known,
        own_server=False, waiting=(), agents=(), pids=pids, sessions=(), reads=False,
        sharing=_sharing(dirs, pids, listed), tool=tool, shared=shared,
        removed=(*_about_roles(own), *_about_entered(entered.goes),
                 *_about_stale_links(_roles())), kept=(), data=(),
        foreign=_foreign(dirs, settings, own, agents, tool), others=(), system=(),
        notes=(*notes, *entered.kept, *entered.left,
               *_about_entries(dirs, roles, False, _go_on(typed))), entered=entered, typed=typed)


def _switch(role: str) -> list[str]:
    """The words after `jobos` that have `on` and `off` for the entry of a role."""
    return autostart._switch(role).split()[1:]


def _roles() -> tuple[str, ...]:
    """`ROLES`, and the icon where JobOS has one for this system. It is ended last, because until
    then it shows how the two others stand."""
    return (*ROLES, "icon") if icon.has_face() else ROLES


def _and(words: Iterable[str]) -> str:
    """Several things as a person names them in a row."""
    *before, last = words
    return f"{', '.join(before)} and {last}" if before else last


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


_READ_IN_DOUBLE_ONES = re.compile("[\"\u201c-\u201e$`%!]|\\\\$")
"""What is not taken as it stands between double quotation marks on Windows: such a mark, of which
PowerShell knows three more, what begins a variable in PowerShell or in `cmd`, a backtick, and a
backslash before the second mark, which a program then takes for a letter."""


def _quoted(*words: str) -> str:
    """Words of a command as the person's shell reads them unchanged: that of Linux and of a Mac,
    and on Windows PowerShell and `cmd`.

    `cmd` knows no single quotation marks, so a word that needs some has double ones there. Where
    something in it would be read between those, it has single ones, which PowerShell alone knows.

    Windows PowerShell 5.1 hands a word with a blank in it to a program between double ones, and
    does nothing about a backslash at its end. The program would read the rest of the line as a part
    of the word. The path of a whole share ends in a backslash, and names the same place without
    it."""
    if autostart._system() != "win32":
        return shlex.join(words)
    words = tuple(word.rstrip("\\") if re.search(r"\s", word) else word for word in words)
    return " ".join(word if re.fullmatch(r"[\w.:/\\=-]+", word)
                    else about.for_powershell(word) if _READ_IN_DOUBLE_ONES.search(word)
                    else f'"{word}"' for word in words)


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


def _about_entries(dirs: paths.Dirs, roles: Iterable[Role], paired: bool, again: str,
                   undeleted: tuple[str, ...] = ()) -> list[str]:
    """What this command leaves that can start a role of this home at login, and what stays with
    it, as sentences. The pairing of a computer that is `paired` ends all the same. `again` is the
    line that goes on (`_go_on`), and `undeleted` is what the person has asked to have deleted with
    the first question."""
    held = [f"{' '.join(role.stays)} {_until(role.name, again)}" for role in roles if role.stays]
    there = [str(one) for one in dict.fromkeys(_three(dirs)) if one.exists()]
    if held and there:
        held.append(f"So JobOS's directories stay for now, with everything "
                    f"{'but the pairing ' * paired}in them: {_and(there)}.")
    if held and undeleted:
        them = " or the ".join(_NOUN[role.name] for role in roles if role.stays)
        held.append(f"{_capital(_and(undeleted))} {'is' if undeleted == (LIST,) else 'are'} not "
                    f"deleted now, although `--delete-data` was typed, because the {them} needs "
                    "JobOS's files as long as something starts it at login.")
    return held


def _about_pairing(dirs: paths.Dirs, found: Iterable[Entry], known: pairing.Pairing | None,
                   unsent: list[ring.Segment], waiting: Iterable[deletions.Deletion],
                   away: bool) -> list[Thing]:
    """The pairing, and each deletion that waits for the server: it goes with the pairing, whether
    or not the server takes it before. `away` is whether the server of the pairing is the one of
    this home and does not run: then nothing is promised of it (`_server_is_off`).

    The files of a pairing are there by their names also where the pairing is none to
    `pairing.load`, because its file is damaged. It can hold a token all the same."""
    said, now, left = [], time.time(), _files(found, Class.PAIRING)
    if known is not None:
        name = f"the pairing with {_job(known)}"
        if away:
            told = "its server does not run now, so it is not told" + (
                f" and {_takes_none(len(unsent))}" if unsent else "")
        else:
            told = "the server is told" + (
                f"; {_recordings(len(unsent))} {_is(unsent)} offered to it first, for at most "
                f"{leaving.LEAVE_SECONDS} seconds" if unsent else "")
        said.append(Thing(f"{name} ({told})", name=name))
    elif left:
        said.append(Thing("what is left of a pairing", dirs.config,
                          sum(one.size for one in left)))
    for one in waiting:
        how = (f"waits for the server at {one.server}" if one.answer is None
               else f"the server at {one.server} has not finished yet")
        asks = ("this computer is no longer paired with it, so it is not asked"
                if not one.of(known) else "that server does not run now, so it is not asked"
                if away else "the server is asked once more")
        said.append(Thing(f"a deletion that {how}, of what this computer recorded "
                          f"{_stretch(one, now)} ({asks})",
                          name="a deletion that waits for the server"))
    return said


def _takes_none(number: int) -> str:
    return (f"takes none of the last {_recordings(number)}" if number > 1
            else "does not take the last recording")


def _server_is_off(ring_: Ring, unsent: list[ring.Segment], waiting: list[deletions.Deletion],
                   again: str, deletes: bool) -> list[str]:
    """What the person reads before the question where the server that this computer is paired with
    is the one of this home, does not run, and has something to do before the pairing ends. This
    command starts no server: somebody has ended it. `again` is the line that goes on (`_go_on`),
    and `deletes` is whether this run can delete the recordings."""
    does, number = [], len(unsent)
    if number:
        does.append(f"it {_takes_none(number)}, which {'stay' if number > 1 else 'stays'} in "
                    f"{ring_.place}{' unless you have the recordings deleted' * deletes}.")
    if waiting:
        does.append("it carries out no deletion that waits.")
    if not does:
        return []
    first, *more = does
    return [" ".join([
        f"The server that this computer is paired with does not run now, so {first}",
        *map(_capital, more),
        f"To have it do its part first, answer no, start it with `{_jobos('server', 'run')}` in a "
        f"terminal of its own, and run {again} again."])]


def _about_deletions(dirs: paths.Dirs, unfinished: Iterable[
        tuple[deletions.Deletion, list[deletions.Held]]]) -> list[Thing]:
    """What is still here of the stretches that the person has had deleted, and of what had been
    deleted on the server. The recorder would remove it once it can, and there will be no
    recorder."""
    said = []
    for one, held in unfinished:
        if held:
            said.append(Thing(
                f"{_recordings(len(held))} {_whose(one, 'have had')} and which {_is(held)} still "
                "here", size=sum(recording.size for recording in held),
                name="recordings that you have had deleted" if one.names is None
                else "recordings whose time was deleted on the server"))
        if log := deletions.windows(dirs, one, held):
            said.append(Thing(f"the log of the windows {_whose(one, 'have had')} and which is "
                              "still here", size=_size([each.path for each in log]),
                              name="a log of the windows that you have had deleted"))
    return said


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
    their list goes on, where nothing does. That is where it cannot be read, also because its disk
    is away, or where an entry has values that JobOS does not write: by such a one more would be
    removed than anybody has asked for, and what else the list was to say cannot be told.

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
    (`deletions.as_they_stand`), and where only the log of the windows is left of its time
    (`deletions.windows`). One that was finished is asked too, for as long as it is on the
    list: a disk that was away can bring a recording back. `closed` is whether no recorder has a
    recording open."""
    unknown, noted = pairing.ring_unknown(dirs) is not None, list(noted)
    looked = deletions.places(dirs) if noted else []
    found = ((one, deletions.held_for(dirs, one, closed or one.shut, looked)) for one in noted)
    return [(one, held) for one, held in found
            if held or unknown or deletions.windows(dirs, one)]


def _of_what_is_here(dirs: paths.Dirs, noted: list[deletions.Deletion], ring_: Ring,
                     said: bool = False) -> list[deletions.Deletion]:
    """Those of these deletions of which something is on this computer, or can be. Where the place
    of the recordings is not known nobody can tell, whatever the list itself says of one. With
    `said` those that the person is told of: one that a server refused long ago is on the list for
    good, and is a matter for the person only where something of it is here."""
    now = time.time()
    found = (_unfinished(dirs, noted) if ring_.place or ring_.behind
             else [(one, []) for one in noted])
    return [one for one, held in found if held or not (said and one.is_silent(now))]


def _begins(dirs: paths.Dirs, known: pairing.Pairing | None) -> int:
    """From which second on what is in the ring was recorded for the pairing `known`. All of it was
    where nothing tells, as `client_run.unsent` and `client_run.of_an_earlier_pairing` have it."""
    try:
        return 0 if known is None else pairing.recorded_since(dirs, known)
    except OSError:
        return 0


def _unsent(dirs: paths.Dirs, ring_: Ring, since: int
            ) -> tuple[list[ring.Segment], list[ring.Segment]]:
    """What of the ring no server has and no deletion covers. First what was recorded for the
    pairing that began at `since`, which a pass delivers, and then what an earlier one has left,
    which none does. While that pairing is in force and the end of each deletion is written down
    (`_note_the_ends`), that is `client_run.unsent` and `client_run.of_an_earlier_pairing`. Nothing
    where the place of the ring is not known, or where the list of deletions cannot be used."""
    noted, unused = _deletions(dirs)
    if unused or not ring_.place:
        return [], []
    there, looked = pairing.ring_dir(dirs), deletions.places(dirs) if noted else []
    have = client_run.delivered(there, client_run.uploaded_file(dirs)) | {
        held.path.name for one in noted     # as `deletions.covered` has it
        for held in deletions.held_for(dirs, one, closed=not one.unfinished(), looked=looked)
        if held.path.parent == there}
    found = [one for one in ring.list_segments(there)
             if one.name not in have and not ring.holds_nothing(there / one.name)]
    return ([one for one in found if one.start >= since],
            [one for one in found if one.start < since])


def _about_agents(agents: Iterable[tuple[dict, bool]]) -> list[Thing]:
    """The plugin in each of these agents. With an agent is whether it is known to have a daily job:
    where none is known, one can be left from a time that was taken back."""
    return [Thing(f"the plugin of the Hermes agent at {agent['home']}, with its settings"
                  + (" and its daily job" if daily else ", and with its daily job if one is set"),
                  name="JobOS's plugin in Hermes") for agent, daily in agents]


def _plugins_of_others(agents: Iterable[tuple[dict, str, bool]]) -> list[str]:
    """What there is to say of the agents on JobOS's list that work for another JobOS."""
    return [f"The plugin in the Hermes agent at {agent['home']} stays: the settings of that agent "
            f"name {another}, so it works for another JobOS."
            for agent, another, _ in agents if another]


def _about_entered(entries: Iterable[connect.Entry]) -> list[Thing]:
    """The entries that `jobos connect` made in the settings of AI agents."""
    return [Thing(f"the entry `{one.name}` in {connect.in_settings(one)}",
                  name="JobOS's entries in AI agents") for one in entries]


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
        # One that a Hermes agent has brought for itself removes the tool too, and is needed now
        # and never again.
        found = found or programs.of_hermes(name)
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
                              env=_for_uv() if words[0] == "uv" else None, **programs.quiet(),
                              **programs.of_the_person())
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


def _for_uv() -> dict[str, str]:
    """The environment in which uv is started. It names the directories where uv keeps this JobOS,
    whatever the terminal says: another JobOS can be in those, and in the usual ones."""
    return {**os.environ, **about.tool_places()}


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


def _is_python(word: str) -> bool:
    """Whether a word of a command line names a Python."""
    name = re.split(r"[/\\]", word)[-1].lower().removesuffix(".exe")
    return re.fullmatch(r"(?:python|pypy)[0-9.]*[a-z]*", name) is not None


def _role_of(words: list[str]) -> tuple[str, str] | None:
    """The role that a command line runs, and what it names with `--home`, which is empty where it
    names nothing. None where it runs none.

    The line begins with JobOS's command, or with a Python that runs it as the module or by its
    path. On a Mac the helper application stands before that Python, starts it and ends with it, and
    in a unit of systemd `env` does, which becomes that Python. Another program that was handed such
    a line, as `ssh` or `tmux` can be, runs no role here, and a person who is told to end the role
    must not be given its number."""
    names = [re.split(r"[/\\]", word)[-1].lower().removesuffix(".exe") for word in words]
    at = (2 if names[:2] in (["jobos", "run"], ["jobos", "face"]) else
          1 if names[:1] == ["env"] else 0)
    if _is_python("".join(words[at:at + 1])):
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
    for role in _roles():
        runs = [*autostart._WORDS[role].split(), "run"]
        if rest[:len(runs)] == runs:
            return role, home
    return None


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


def _directory_at(text: str) -> str:
    """The longest beginning of `text` that is the whole path of a directory and has a blank or
    nothing behind it. Empty where there is none."""
    while text and not (os.path.isabs(text) and os.path.isdir(text)):
        text = text.rpartition(" ")[0]
    return text


def _home_on_a_mac(pid: int, line: str) -> paths.Dirs | None:
    """The home of the role that runs under the number `pid` with the command line `line`, which
    names none. It is in the environment that the role was started with. A Mac shows that of one
    program behind its command line, with a blank before each variable and no sign where a value
    has one in it. None where it shows none of it or not all, where the number is another program's
    by now, and where it can be read in two ways.

    There can be secrets in an environment. So no other program is asked for, and nothing of what
    is shown is kept, said or written but this home."""
    shown = (_ask("ps", "-xwwE", "-o", "command=", "-p", str(pid)) or "").rstrip("\n")
    if not shown.startswith(line):
        return None
    homes, accounts = (
        {_directory_at(value) for value in re.findall(
            rf" {name}=(.*?)(?= [A-Za-z_]\w*=|$)", shown.removeprefix(line), re.DOTALL) if value}
        for name in ("JOBOS_HOME", "HOME"))
    if len(homes) > 1 or "" in homes:
        return None
    if homes:
        return paths.dirs({"JOBOS_HOME": homes.pop()})
    return _without_home() if len(accounts) == 1 and paths.is_one_place(
        Path(accounts.pop()), Path.home()) else None


def _without_home() -> paths.Dirs:
    """The three directories of the JobOS of this account that has no `--home`."""
    return paths.dirs({name: value for name, value in os.environ.items() if name != "JOBOS_HOME"})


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
            # these two lists shows. Nothing on Windows shows it.
            of = paths.dirs({"JOBOS_HOME": home}) if Path(home).is_absolute() else None
            if role and not home and system == "darwin":
                of = _home_on_a_mac(int(numbers[1]), numbers[3])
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
    wrote = {"server": running.state_file(dirs), "icon": icon._front(dirs) / icon.NOTE}
    if _is_findable(dirs, ring_):
        wrote["client"] = pairing.recorder_dir(dirs) / "status.json"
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


def _is_findable(dirs: paths.Dirs, ring_: Ring) -> bool:
    """Whether the recorder of this home can be looked for by its lock and its status, which are in
    the ring that it has claimed (`pairing.recorder_dir`). It has noted which one that is. For one
    that has not, the settings have to give a whole path."""
    noted = pairing.noted(pairing.ring_note(dirs)).get("ring")
    return ring_.whole or noted is not None and pairing.is_claimed(noted)


def _written_down(dirs: paths.Dirs, listed: list[Process] | None) -> frozenset[int]:
    """`_own_pids` for the home `dirs`, which is not the one that is being removed."""
    try:
        return _own_pids(dirs, Ring(None, whole=pairing.ring_dir(dirs).is_absolute()), listed)
    except OSError:
        return frozenset()


def _is_ours(process: Process, dirs: paths.Dirs, pids: frozenset[int]) -> bool:
    """Whether a process runs a role of the home `dirs`. One home can be written in two ways."""
    if process.dirs is None:
        return process.pid in pids
    return _is_one_home(process.dirs, dirs)


def _is_one_home(one: paths.Dirs, other: paths.Dirs) -> bool:
    return all(map(paths.is_one_place, _three(one), _three(other)))


def _role(name: str, dirs: paths.Dirs, ring_: Ring, pids: frozenset[int],
          listed: list[Process] | None) -> Role:
    entry, stays = _at_login(name, dirs)
    other = _another(name) if entry else ""
    return Role(name, _runs(name, dirs, ring_, pids, listed), "" if other else entry, stays, other)


def _runs(role: str, dirs: paths.Dirs, ring_: Ring, pids: frozenset[int],
          listed: list[Process] | None) -> bool | None:
    """Whether the role of this home runs. None where that cannot be told, and then nothing that it
    uses may be removed either.

    It runs where the commands that end one find it, and where the list of the programs shows it: a
    server that has no time to answer is found by the list alone. Where those commands cannot tell,
    or a recorder cannot be looked for (`_is_findable`), the list decides."""
    if any(one.role == role and _is_ours(one, dirs, pids) for one in listed or []):
        return True
    try:
        told = (running.runs(dirs) if role == "server"
                else autostart.runs(role) if role == "icon" or _is_findable(dirs, ring_) else None)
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


def _another(role: str) -> str:
    """The Python of another JobOS that the entry for a role of this home starts, by the rule of
    `jobos update`. Empty where the entry starts this one or nobody's. Where that cannot be told,
    the entry is taken for this one's, as `_at_login` has it."""
    from jobos import update        # which uses this module itself

    try:
        return update._other(autostart._way(role)) or ""
    except (autostart.Unsupported, OSError):
        return ""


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


def _until(role: str, again: str) -> str:
    """What follows on what keeps a role from being ended for good. `again` is the line that goes
    on (`_go_on`)."""
    return (f"Until then everything that the {_NOUN[role]} uses stays. {again} then goes on with "
            "it.")


def _sharing(dirs: paths.Dirs, pids: frozenset[int], listed: list[Process] | None) -> str:
    """The other JobOS of this account that have an entry for a start at login or a role that
    runs, as the end of a sentence that says for whom something stays. Empty where there is none.

    Where it cannot be told what runs or what has an entry, one is taken to be there. What the
    copies share is then left for the person to remove, and not taken from under a program that
    uses it. Where nothing tells the home of a role or of an entry, that is said, and it is not
    taken for the JobOS without `--home`, which can be the one that is being removed.
    """
    found: dict[str | None, list[str]] = {}     # by the home, None where nothing tells it
    starts = _starts()
    for one in starts or []:
        if not one.is_for(dirs) and not (one.own and one.home is None):
            found.setdefault(one.home, []).append(one.how)
    plain, theirs = _without_home(), [one for one in listed or []
                                      if one.role and not _is_ours(one, dirs, pids)]
    wrote = _written_down(plain, listed) if any(one.dirs is None for one in theirs) else ()
    for one in theirs:
        home, said = "", f"its {_NOUN[one.role]} runs"
        if one.dirs is None and one.pid not in wrote:
            if one.parent in [other.pid for other in theirs if other.role == one.role]:
                continue        # the number of the one that started it is told
            home, said = None, f"{said} as process {one.pid}"
        elif one.dirs is not None and not _is_one_home(one.dirs, plain):
            home = str(_common_parent(one.dirs) or "")
        if said not in found.setdefault(home, []):
            found[home].append(said)
    if found:
        whose = {None: "a JobOS whose home cannot be told", "": "the JobOS that has no `--home`"}
        return _and(f"{whose.get(home, f'the JobOS in {home}')} ({', '.join(why)})"
                    for home, why in found.items())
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
        own = {autostart._way(role).how for role in _roles()}
    except autostart.Unsupported:
        return []
    system, found, roles = autostart._system(), [], "|".join(_roles())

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
                if named := re.fullmatch(rf"JobOS ({roles})(?: [0-9a-f]{{8}})?", name):
                    note(named[1], f'the value "{name}" of the registry key '
                                   f"HKCU\\{autostart.RUN_KEY}", name, _words_of_windows(str(line)))
        return found
    directory, form = (
        (Path.home() / "Library" / "LaunchAgents", re.escape(autostart.AGENT)
         + rf"\.({roles})(?:\.[0-9a-f]{{8}})?\.plist") if system == "darwin" else
        (autostart._config_home() / "systemd" / "user",
         rf"jobos-(?:[0-9a-f]{{8}}-)?({roles})\.service"))
    try:
        there = own_files.matching(directory, re.compile(form))
    except OSError:
        return None
    for path in there:
        role = re.fullmatch(form, path.name)[1]
        if system == "darwin":
            note(role, f"the launchd agent {path.stem}", path.stem, _words_of_file(path), path)
        else:
            note(role, f"the systemd user unit {path.name}", path.name, _words_of_file(path), path)
    return found


def _common_parent(dirs: paths.Dirs) -> Path | None:
    """The one directory that holds the three, where there is one: that of `JOBOS_HOME`, and on
    Windows and a Mac the one that is made with them."""
    parents = {directory.parent for directory in _three(dirs)}
    return parents.pop() if len(parents) == 1 else None


def _made_around(dirs: paths.Dirs) -> Path | None:
    """The directory that JobOS has made around the three, as on Windows and on a Mac. The one that
    `JOBOS_HOME` names is the person's, and so is what holds a directory in which the variables
    have put all three."""
    named = os.environ.get("JOBOS_HOME") or len(set(_three(dirs))) < 3
    return None if named else _common_parent(dirs)


# -- the agents --------------------------------------------------------------------------------

def _agents(dirs: paths.Dirs) -> tuple[tuple[dict, ...], tuple[str, ...], tuple[str, ...]]:
    """The Hermes agents that have the plugin of this home: those on JobOS's list, and the one that
    `hermes` uses when none is named. An older JobOS kept no list, and an agent that it was
    installed for is not on it. With them, in sentences, what keeps this command from telling
    whether those are all: a list that is damaged, and a Hermes that does not answer. And what
    there is to say of the other agents that have the plugin (`_unlisted_agents`)."""
    known, command, untold = hermes.known_agents(dirs), hermes.program(), []
    damaged = _why_no_list(dirs, known)
    if damaged:
        untold.append(f"JobOS's list of Hermes agents, {hermes.agents_file(dirs)}, cannot be used: "
                      f"{damaged}. An agent that only the list names is not in this plan, and the "
                      "list stays.")
    if command is None:
        return tuple(known), tuple(untold), ()
    home = told = None
    try:
        home = hermes.Hermes(command).home()
        plugin = home / "plugins" / hermes.PLUGIN
        if ((os.path.isdir(plugin) or hermes.shut({"home": home}))
                and not any(hermes._same(agent["home"], home) for agent in known)):
            told = hermes.Hermes(command).setting(f"{hermes.ENTRY}.settings")
    except hermes.HermesFailed as error:
        untold.append(_sentence("Whether the Hermes agent that `hermes` uses when none is named "
                                f"has JobOS's plugin cannot be told: {error}"))
    own = hermes.own_files(dirs)
    if isinstance(told, dict) and any(hermes._is_own(told.get(key), file)
                                      for key, file in own.items()):
        known.append({"home": str(home), "profile": None, "job": ""})
    return tuple(known), tuple(untold), _unlisted_agents(dirs, home, known)


def _not_taken_out(dirs: paths.Dirs, agents: Iterable[dict], sharing: str, again: str) -> str:
    """Why the plugin stays in the Hermes agents, as a sentence, and nothing where it goes. Whose it
    is stands in the settings of the agent, for which `hermes` is asked. Without that command it can
    be the plugin of another JobOS, where the account has one (`_sharing`). `again` is the line that
    goes on (`_go_on`)."""
    homes = [f"the Hermes agent at {one['home']}" for one in agents]
    if not homes:
        return ""
    where, link = _and(homes), _link_in_the_way(dirs, [hermes.agents_file(dirs)])
    if link:
        return (f"The plugin stays in {where}: taking it out changes JobOS's list of agents, and "
                f"{link} is a link. `{_jobos('hermes', 'remove')}` takes it out.")
    if sharing and hermes.program() is None:
        return (f"The plugin stays in {where}: the `hermes` command was not found, and without it "
                f"nothing tells whether the plugin is for this JobOS or for {sharing}. Once the "
                f"command is there, {again} takes out what is for this one.")
    return ""


def _entered(dirs: paths.Dirs) -> connect.Entered:
    """The entries that `jobos connect` made in the settings of AI agents, and which of them go
    (`connect.entered`). To take one out is to change JobOS's list of them, so none goes where a
    link stands in the way to that."""
    found = connect.entered(dirs)
    link = _link_in_the_way(dirs, [connect.entries_file(dirs)])
    if not link:
        return found
    return found._replace(goes=[], left=[*found.left, *(
        f"The entry `{one.name}` stays in {connect.in_settings(one)}: taking it out changes "
        f"JobOS's list of its entries, and {link} is a link. "
        f"`{_jobos('disconnect', one.job, one.agent)}` takes it out." for one in found.goes)])


def _whose_plugin(dirs: paths.Dirs, agent: dict) -> tuple[str, bool]:
    """The file of another JobOS that the settings of an agent name, and whether they set a time for
    the daily job. The plugin in the agent is the other one's then. Empty where they name none, and
    where Hermes does not tell: that is found again, and said, when the plugin is to be taken out
    (`hermes.remove`)."""
    command = hermes.program()
    if command is None:
        return "", False
    try:
        told = hermes.Hermes(command, hermes._name(agent)).setting(f"{hermes.ENTRY}.settings")
    except hermes.HermesFailed:
        return "", False
    return (hermes._file_of_another(dirs, told) or "",
            isinstance(told, dict) and bool(told.get("evening")))


def _why_no_list(dirs: paths.Dirs, known: list[dict]) -> str:
    """Why JobOS's list of agents does not tell all of them, though the file is there. `known` is
    what could be read of it. Empty where it does."""
    path, nothing = hermes.agents_file(dirs), object()
    try:
        held = files.read_json(path, default=nothing)
    except OSError as error:
        return (error.strerror or str(error)).rstrip(".")
    if held is nothing and not os.path.lexists(path):
        return ""
    whole = isinstance(held, list) and len(held) == len(known)
    return "" if whole else "it does not hold a list of agents"


def _unlisted_agents(dirs: paths.Dirs, home: Path | None, known: list[dict]) -> tuple[str, ...]:
    """What there is to say of agents that have the plugin and are not among those that are `known`:
    an older JobOS kept no list. `home` is that of the agent that `hermes` uses when none is named.
    Hermes has the agents with a name in a directory `profiles` of the home of the one without."""
    takes = "takes JobOS out of it, as long as the tool is there."
    line, names = _jobos("hermes", "remove", "--profile"), None
    if home is not None:
        root = home.parent if home.parent.name == "profiles" else home / "profiles"
        with contextlib.suppress(OSError):
            names = sorted(os.listdir(root)) if os.path.lexists(root) else []
    homes = {} if names is None else {"default": root.parent, **{
        name: root / name for name in names if _AGENT.fullmatch(name)}}
    has = {name: _has_plugin({"home": one}) for name, one in homes.items()
           if not any(hermes._same(each["home"], one) for each in known)}
    said = [f"The Hermes agent `{name}` has JobOS's plugin and is not on JobOS's list, so it is "
            f"not in this plan. `{line} {name}` {takes}" for name in has
            if has[name] and not _whose_plugin(dirs, {"home": homes[name], "profile": name})[0]]
    if names is None or None in has.values():
        said.append("A Hermes agent with a name of its own that an older JobOS was installed for "
                    f"is not on JobOS's list, and is not in this plan. `{line} NAME` {takes}")
    return tuple(said)


_AGENT = re.compile(r"[a-z0-9][a-z0-9_-]{0,63}")
"""The names that Hermes takes for an agent. A directory beside them that has another one, such as a
copy that a person keeps, is no agent, and no line with its name goes well."""


def _about_reader(dirs: paths.Dirs, on: bool, sessions: Iterable[str]) -> list[Thing]:
    """The reader's tab in the browser. One that an earlier run of this command could not close is
    named with what stayed for it."""
    what = "the tab of the reader of chats in Chrome"
    if _left_open(dirs):
        stayed = [*(dirs.state / "reader" / one for one in sessions), reader_run.switch_file(dirs)]
        what += (", which an earlier `jobos uninstall` could not close and for which "
                 f"{_and(map(str, stayed))} stayed")
    elif not on:
        return []
    return [Thing(what, name="the tab of the reader of chats")]


def _left_open(dirs: paths.Dirs) -> bool:
    """Whether an earlier run of this command could not end the reader's session (`_end_reader`)."""
    try:
        found = files.read_json(reader_run.switch_file(dirs))
    except OSError:
        return False
    return isinstance(found, dict) and found.get("left_open") is True


def _sessions(dirs: paths.Dirs, known: pairing.Pairing | None) -> tuple[str, ...]:
    """The reader's sessions in the browser: each has a directory of its name, which stays when
    the reader is switched off, and `known` is the pairing for whose job the reader is on."""
    found = [path.name for path in own_files.readable(dirs.state / "reader", re.compile("jobos-.+"))
             if path.is_dir()]
    if known is not None:
        found.append(browser.session_name(str(known.job.get("slug", ""))))
    return tuple(dict.fromkeys(found))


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
WINDOWS = "the log of the windows that were in front"
CERTIFICATE = "the certificate of the helper application and its key"
FFMPEG = "the ffmpeg that JobOS has fetched"
EXTENSION = "the extension of GNOME that tells JobOS the open windows"
RULE = "the rule of KDE Plasma that hides notifications while the screen is shared"


def _working(found: Iterable[Entry]) -> list[Group]:
    """The logs and the working files. Those that the recorder keeps beside its recordings are
    named with the ring. The certificate of a Mac and an ffmpeg of JobOS's own are each named by
    itself."""
    ring_dirs = {one.path for one in found if one.own and one.what is Class.RECORDINGS}

    def name(one: Entry) -> tuple[str, str]:
        beside, signing = os.path.dirname(one.path), os.path.join(one.top, macos_sign.DIRECTORY)
        if beside in ring_dirs:
            return "the recorder's working files", beside
        if beside == os.path.join(one.top, programs.FETCHED):
            return FFMPEG, beside
        return ((CERTIFICATE, signing) if Path(one.path).is_relative_to(signing)
                else (LOGS, one.top))

    return _grouped(_files(found, Class.WORKING), name)


def _delete_the_keychain(dirs: paths.Dirs, found: Iterable[Entry], going: Iterable[Entry]) -> None:
    """Have macOS delete the keychain with this Mac's certificate, which takes it out of the
    account's list of keychains as well. That removes the directory whole. So it is done only where
    all that is in it goes, and what is still there afterward is removed or named as any other."""
    place, goes = dirs.config / macos_sign.DIRECTORY, {one.path for one in going}
    inside = [one.path for one in found
              if one.kind is not Kind.DIRECTORY and Path(one.path).is_relative_to(place)]
    if autostart._system() == "darwin" and inside and goes.issuperset(inside):
        macos_sign.remove(dirs)


def _in_place(dirs: paths.Dirs, found: Iterable[Entry]) -> list[Group]:
    """The recordings and the records where JobOS keeps them, and whatever recording is elsewhere in
    the data directory. What waits for the records is among the logs, in a directory of its own,
    which is named with it."""
    ours = {one.path for one in found if one.own and one.what is Class.RECORDINGS}
    there: dict[str, list[Entry]] = {}
    for one in _files(found, Class.RECORDINGS, Class.RECORDS):
        beside = os.path.dirname(one.path)
        if one.path.endswith(front_log.SUFFIX):
            continue        # it has a line of its own (`_elsewhere`)
        if one.what is Class.RECORDS and one.top == str(dirs.state):
            there.setdefault(beside, []).append(one)
        elif one.what is Class.RECORDS or one.top == str(dirs.data) or beside in ours:
            there.setdefault(one.top, []).append(one)
    return [Group(_and(f"the {what.value}" for what in (Class.RECORDINGS, Class.RECORDS)
                       if any(one.what is what for one in those)), Path(top), tuple(those))
            for top, those in there.items()]


def _elsewhere(dirs: paths.Dirs, found: Iterable[Entry], ring_: Ring) -> list[Group]:
    """The recordings in the two other directories. The recorder's settings had put the ring there,
    or have it there now. The log of the windows is always there."""
    in_place = {one.path for group in _in_place(dirs, found) for one in group.files}

    def name(one: Entry) -> tuple[str, str]:
        beside = os.path.dirname(one.path)
        if beside == str(ring_.place):
            return "the recorder's recordings", beside
        if one.path.endswith(front_log.SUFFIX):
            return WINDOWS, beside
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


def _beside_the_three(dirs: paths.Dirs) -> list[str]:
    """What else is in the directory that JobOS has made around the three, in one line. That one has
    JobOS's name, so a person takes what is in it for JobOS's."""
    around, three = _made_around(dirs), _three(dirs)
    names = [path.name for path in own_files.readable(around, re.compile(".+", re.DOTALL))
             if path not in three] if around else []
    return [f"{_named(names)} in {around}"] if names else []


def _beside_the_plugin(agents: Iterable[dict]) -> list[str]:
    """What stays in the plugin's directory of these agents, because JobOS did not put it there, in
    one line for each directory. `hermes.remove` tells it the same way once the plugin is gone."""
    there: dict[Path, list[str]] = {}
    for agent in agents:
        target = Path(agent["home"]) / "plugins" / hermes.PLUGIN
        if os.path.islink(target):
            there[target.parent] = [f"{target.name}, a link,"]
            continue
        with contextlib.suppress(OSError):      # it is not there, or this account cannot look
            own = {*hermes.plugin_files(target).values()}
            for path in sorted(target.rglob("*")):
                if (not stat.S_ISDIR(os.lstat(path).st_mode) and path not in own
                        and target / "__pycache__" not in path.parents):
                    there.setdefault(path.parent, []).append(path.name)
    return [f"{_named(names)} in {above}" for above, names in there.items()]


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


def _for_leaving(dirs: paths.Dirs) -> list[Path]:
    """What is written or removed where a pairing ends, beside the recordings (`leaving.leave`)."""
    return [pairing.settings_file(dirs), pairing.paired_flag(dirs), pairing.paused_flag(dirs),
            pairing.recorded_for_file(dirs), client_run.unanswered_file(dirs),
            client_run.request_file(dirs),
            client_run.kept_dir(dirs) / "recorder.lock", reader_run.switch_file(dirs),
            reader_run.status_file(dirs), *_for_deletions(dirs)]


def _no_lock(dirs: paths.Dirs) -> Unheld | None:
    """What keeps the lock from being made that has the ring stay as it is while the recorder ends,
    as far as a look tells: it makes no file to find that out. The lock is made in the state
    directory. Its disk can have been taken away since the recorder started, and it can take no
    file. Windows does not say so of a directory, and no system says whether a disk locks files.
    That is seen when the lock is made (`_end_recorder`)."""
    state, away = dirs.state, _out_of_reach(dirs.state)
    if away:
        return Unheld(away)
    there = _nearest(state)
    if not os.access(there, os.W_OK | os.X_OK):
        return Unheld(f"no file can be made in {there}", state if there == state else None)
    return None


def _not_ended(unheld: Unheld, runs: bool | None, entry: str) -> str:
    """Why the recorder is not ended, as sentences. `entry` is what starts it at login."""
    return ("The recorder" + (", if it runs, which cannot be told," if runs is None else "")
            + " is not ended" + (f", and {entry} stays, which starts it at login" if entry else "")
            + ". At its end it delivers once more, which can take recordings out of the ring that "
              f"stay, and the lock that keeps them there cannot be made: {unheld.why}.")


def _serves_on(runs: bool | None, entry: str) -> str:
    """Why the server of this home is not ended as long as this computer stays paired with it, as
    sentences. `entry` is what starts it at login. Whoever ends the pairing needs it: once it has
    ended nobody can deliver the last recordings, and it goes on listing this computer."""
    stays = f"{entry} stays, which starts " if entry else ""
    if runs is False:
        return ((f"{_capital(stays)}the server at login. " if entry else "")
                + "The server that this computer is paired with does not run now. Start it before "
                  f"the pairing ends, with `{_jobos('server', 'run')}` in a terminal of its own, "
                  "so that it takes the last recordings and is told that the computer leaves.")
    return ("The server" + (", if it runs, which cannot be told," if runs is None else "")
            + " is not ended" + (f", and {stays}it at login" if entry else "")
            + ". This computer is paired with it. Leave it running until the pairing has ended: "
              "one that does not run takes no recordings and is not told that the computer leaves.")


def _stuck(dirs: paths.Dirs, known: pairing.Pairing | None, unheld: Unheld | None,
           typed: tuple[str, ...] = ()) -> str:
    """Why the pairing `known` is not ended by this command, as sentences, with the commands that go
    on, in their order. Empty where it is. `unheld` is why the recorder goes on, where it does: no
    pairing ends beside a recorder that nothing keeps from the ring."""
    link = known is not None and _link_in_the_way(dirs, _for_leaving(dirs))
    if not (link or unheld):
        return ""
    stop, again = f"`{_jobos('client', 'stop')}`", _go_on(typed)
    # After that a later pairing for the same job goes on with the ring. So what was to go goes.
    deletes = ["--delete-recordings"] if "--delete-data" in typed else []
    leave = f"`{_jobos('client', 'leave', *deletes)}`"
    stays, then = "JobOS's directories and the recordings stay as they are", f"{again} goes on."
    lost = link and _lost(dirs)
    needs = [*([f"files can be made in {unheld.refuses}"] if unheld and unheld.refuses else []),
             *([f"{lost} is there again"] if lost else [])]
    once = f"Once {_and(needs)}, " if needs else ""
    if link:
        said = (f", because {link} is a link, and this command changes nothing at a link or behind "
                f"one. {stays} until the pairing has ended.")
        if not unheld:
            then = f"{once}{leave} ends it, and {again} then goes on."
            return f"This computer stays paired with {_job(known)}{said} {then}"
        then = f"{leave} ends the pairing, and {again} then goes on."
    else:
        said = f", and {stays}{'' if unheld.refuses else ' until the recorder has ended'}."
    return (f"This computer stays paired with {_job(known)}{said} {stop} ends the recorder. "
            f"{once or 'After that '}{then}")


def _lost(dirs: paths.Dirs) -> str:
    """Where the list of the deletions, or the lock that it is written under, is to be and is not
    now: a link on the way leads there, as to a disk that was taken away. Empty where none does.
    Until it is there again no leaving goes on, because nobody can tell what may be delivered."""
    return next((os.path.realpath(_nearest(one)) for one in (
        deletions.deletions_file(dirs), dirs.state / "deletions" / "recorder.lock")
        if _out_of_reach(one)), "")


def _not_used(dirs: paths.Dirs, unused: str) -> str:
    """That nothing is delivered without the list of the deletions. A path behind a colon is taken
    for one to be copied and not broken in a terminal (`Terminal.say`), so none stands there."""
    which, why = ("", f", because {unused}") if " is a link to " in unused else (
        f", {deletions.deletions_file(dirs)},", f": {unused}")
    return (f"{_capital(LIST)}{which} cannot be used now{why}. So no server is asked for a "
            "deletion on it, and no recording is delivered any more, because one that you had "
            "deleted can be among them.")


def _not_carried_out(blocked: str) -> list[str]:
    return [f"No deletion goes on, because {blocked}. What is still here of the recordings that "
            "one was for stays with the others."]


def _unread(found: Iterable[Entry]) -> list[str]:
    """What there is to say of a place that the system does not let this command look at."""
    return [_sentence(f"What is in {one.path} is not known, because it cannot be read: {one.error}")
            + " It is left." for one in found if one.error]


def _files_in(directory: Path) -> Iterator[str]:
    """Every file in `directory` and below it."""
    for at, _, names in os.walk(directory):
        yield from (os.path.join(at, name) for name in names)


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
        return Ring(None, AWAY, behind=place)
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


def _unknown_places(settings: dict | None, ring_: Ring, waits: bool) -> list[str]:
    """What there is to say of the places that the recorder's settings do not tell, or at which a
    link keeps this command away, or which are not there. Recordings in the three directories are on
    the list whatever the settings say. `waits` is whether a deletion was to go on there."""
    said = [] if ring_.place else [
        f"Where the recorder keeps its recordings is not known, because {ring_.why}. Recordings "
        "outside JobOS's directories are not counted or deleted, "
        + ("nothing is delivered, and no deletion goes on." if waits else
           "and nothing is delivered.") if ring_.behind is None else
        f"The recordings in {ring_.behind} are not "
        f"{'delivered' if ring_.listed else 'counted, delivered or deleted'}, because "
        f"{ring_.why}{', and no deletion goes on' * waits}."
        + (" They stay as they are." if ring_.why == AWAY else "")]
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
        found += _by_name(moved["state_dir"] / "front", FRONT_FILES)
        if front_log.written(moved["state_dir"] / "front"):     # a day has a hundred of them
            found.append(moved["state_dir"] / "front" / f"w-*{front_log.SUFFIX}")
    for key in ("status_path", "log_path"):
        if key in moved:
            found += _by_name(moved[key].parent, (moved[key].name,))
    there = [str(path) for path in dict.fromkeys(found)
             if not any(_inside(path.parent, directory) for directory in _three(dirs))]
    if not there:
        return []
    return ["The recorder's settings name places outside JobOS's directories. What it wrote there "
            f"stays, because a file of yours can have the name: {_and(there)}."]


def _in_the_ring(plan: Plan) -> list[ring.Segment]:
    """The recordings in the ring now. None where its place is not known."""
    return ring.list_segments(plan.ring.place) if plan.ring.place else []


def _is_never_sent(dirs: paths.Dirs) -> bool:
    """Whether every later pairing sets aside what is in the ring now (`client_run.set_aside`)."""
    return pairing.is_kept(dirs) or pairing.recorded_for(dirs) is None


def _not_deleted(plan: Plan, still: Iterable[str]) -> str:
    """That the recordings of the ring stay although the person had said yes to their deletion, as a
    sentence: the files stay for the roles `still`. Empty where the ring has none, or where nobody
    can tell."""
    there = _in_the_ring(plan)
    if not there:
        return ""
    them, roles = "it" if len(there) == 1 else "them", " or the ".join(
        _NOUN[role] for role in _roles() if role in still)
    return (f"The {_recordings(len(there))} in {plan.ring.place} {_is(there)} not deleted, because "
            f"JobOS's files stay as long as the {roles} runs or starts at login; "
            + (f"no later pairing sends {them}, and " if _is_never_sent(plan.dirs) else "")
            + f"{_go_on(plan.typed, '--delete-data')} deletes {them} after that.")


def _ring_stays(ring_: Ring, delete: bool = False) -> list[str]:
    """What the summary says of recordings that this command did not look at, with the line that
    deletes them later where the person wants to `delete` them and their disk is away."""
    if ring_.place or ring_.listed:
        return []
    if ring_.why == AWAY:
        return [f"The recordings in {ring_.behind} stay as they are, because {AWAY}."
                + (f" Once it is there again, `{_recordings_by_hand(ring_.behind)}` deletes them, "
                   "and leaves the directory itself and whatever else is in it." if delete else "")]
    if ring_.behind:
        return [f"The recordings in {ring_.behind} stay, because {ring_.why}."]
    return [f"Where the recorder keeps its recordings is not known, because {ring_.why}. "
            "Recordings outside JobOS's directories stay."]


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
    return [path for path in own_files.readable(Path(where), _SOCKET)
            if own_files.of_this_account(path, stat.S_ISSOCK)
            and not running.alive(int(_SOCKET.fullmatch(path.name)[1]))]


def _made_to_play() -> list[Path]:
    """The copies of recordings that a server made to be played and that are still there."""
    return [path for path in own_files.readable(Path(tempfile.gettempdir()), _TO_PLAY)
            if own_files.of_this_account(path, stat.S_ISREG)]


def _locks_of_the_application() -> list[Path]:
    """The locks that the helper application of a Mac has made. It writes nothing into one."""
    if autostart._system() != "darwin":
        return []
    return [path for path in own_files.readable(Path(tempfile.gettempdir()), _ASKING)
            if own_files.of_this_account(path, stat.S_ISREG) and not _size([path])]


def _screens(temporary: Path | None = None) -> list[Path]:
    """`own_files.picture_dirs`, of the temporary directory of this command where none is given."""
    return own_files.picture_dirs(temporary or Path(tempfile.gettempdir()))


def _looked_at(temporary: Path | None = None) -> list[Path]:
    """`own_files.pictures`, of the temporary directory of this command where none is given."""
    return own_files.pictures(temporary or Path(tempfile.gettempdir()))


def _about_files(found: Iterable[Entry]) -> list[Thing]:
    """The logs and working files of this home, by the directory that holds them."""
    return sorted((group.thing for group in _working(found)), key=lambda thing: thing.what != LOGS)


def _about_sockets() -> list[Thing]:
    sockets = _sockets()
    return [Thing("what a recorder that was killed has left", sockets[0].parent)] if sockets else []


def _about_temporary(agents: Iterable[dict]) -> list[Thing]:
    """What JobOS has left in the temporary directory, for whichever home. Where that is the one of
    these agents, its pictures are named with the agent."""
    here, played = Path(tempfile.gettempdir()), _made_to_play()
    said = [Thing("copies of recordings that were made to be played", here,
                  _size(played))] if played else []
    if _locks_of_the_application():
        said.append(Thing("empty files that the application left behind", here))
    if any(paths.is_one_place(hermes.temporary_of(agent), here) for agent in agents):
        return said
    return [*said, *_about_pictures(here)]


def _about_pictures(temporary: Path) -> list[Thing]:
    seen = _looked_at(temporary)
    return [Thing("pictures of the recorded screen that an agent looked at",
                  temporary / own_files.SCREENS, _size(seen),
                  "pictures that an agent looked at")] if seen else []


def _pictures_of(agents: Iterable[dict]) -> list[Thing]:
    """The pictures that these agents looked at, which go with the plugin. Once an agent is off
    JobOS's list, no later run finds them."""
    return [thing for agent in agents if not hermes.link_to_pictures(agent)
            for thing in _about_pictures(hermes.temporary_of(agent))]


def _pictures_stay(agent: dict) -> list[str]:
    """What there is to say of an agent's pictures where the plugin stays in it."""
    at = hermes.temporary_of(agent)
    if hermes.link_to_pictures(agent) or not _looked_at(at):
        return hermes.pictures_behind_a_link(agent)
    return [f"Pictures of the recorded screen that the Hermes agent at {agent['home']} looked at "
            f"stay in {at / own_files.SCREENS}."]


def _pictures_elsewhere(agents: Iterable[dict]) -> list[str]:
    """Where the pictures of agents lie of which this command does not know. Without Hermes on this
    computer there is none to speak of."""
    if hermes.program() is None and not list(agents):
        return []
    return ["Pictures of the recorded screen that another Hermes agent looked at are not in this "
            "plan: they lie in cache/scratch/jobos-screens below the home of that agent, or in "
            "jobos-screens in the temporary directory that it was started with."]


def _set_aside(dirs: paths.Dirs) -> list[tuple[Path, ring.Segment]]:
    """The recordings of earlier pairings that no server has, each with its directory."""
    try:
        directories = [path for path in client_run.set_aside_dir(dirs).iterdir()
                       if path.is_dir() and not client_run.is_sent(path)]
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


LIST = describe.LIST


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


NOTES = "the notes of which recordings a server has"


def _notes_that_stay(dirs: paths.Dirs, found: Iterable[Entry], ring_: Ring,
                     offered: Iterable[ring.Segment] = ()) -> Group | None:
    """What says which recordings of the ring a server has, and for whom they were recorded, where
    the ring stays: as long as a server has one that is there or can be there, or takes one of
    those that are `offered` to it. A later plan counts by them, and a later pairing goes by them
    (`pairing.keep`). They are working files, and go as such where no server has any."""
    if not offered and not (client_run.delivered(ring_.place, client_run.uploaded_file(dirs))
                            if ring_.place else _named_by_a_server(dirs)):
        return None
    names = client_run.uploaded_file(dirs), pairing.recorded_for_file(dirs)
    those = tuple(one for one in _files(found, Class.WORKING) if any(
        one.path.endswith(path.name) and _inside(Path(one.path), path) for path in names))
    return Group(NOTES, Path(those[0].top), those) if those else None


def _named_by_a_server(dirs: paths.Dirs) -> dict:
    """What the notes of the ring say that a server has, whether it is in the ring now or not."""
    named = files.read_json(client_run.uploaded_file(dirs), default={})
    return named if isinstance(named, dict) else {}


def _keeps_notes(dirs: paths.Dirs, ring_: Ring) -> bool:
    """Have the notes of the ring stay with it, and note that the person keeps it. False where they
    go: no server has anything of it, or that cannot be noted. A later pairing would take them for
    those of a job that the person has only left then, and remove what a server has."""
    return (_notes_that_stay(dirs, own_files.walk(dirs), ring_) is not None
            and _noted_as_kept(dirs))


def _keep_the_ring(dirs: paths.Dirs) -> None:
    """Have no later pairing send or remove what is in the ring, whatever becomes of this command
    from here on: the person keeps it, or has it deleted and that is not done yet. It is noted while
    the pairing is still there. Whether a recording is in the ring now does not matter, because its
    disk can be away.

    A later pairing sends the ring where one note names its job, and removes from it what the other
    names (`client_run.set_aside`). Without them the ring is another's to every pairing. So nothing
    is noted where they say nothing, and the notes go where nothing can be added to them, as on a
    full disk. Raises the `OSError` where that fails as well."""
    notes = [path for path, says in (
        (pairing.recorded_for_file(dirs), pairing.recorded_for(dirs)),
        (client_run.uploaded_file(dirs), _named_by_a_server(dirs))) if says]
    if notes and not _noted_as_kept(dirs):
        for path in notes:
            if link := _link_in_the_way(dirs, [path]):
                raise OSError(errno.ELOOP, "it is a link", link)
            files.remove(path)


def _noted_as_kept(dirs: paths.Dirs) -> bool:
    """Whether it could be noted that the person keeps the ring."""
    if _link_in_the_way(dirs, [pairing.recorded_for_file(dirs)]):
        return False
    try:
        pairing.keep(dirs)
    except OSError:
        return False
    return True


def _covered(dirs: paths.Dirs, found: Iterable[Entry], ring_: Ring) -> list[str] | None:
    """The recordings for which the list of the deletions stays also after a yes to everything, as
    long as one of them is there: those that it covers, with the log of the windows of their time,
    and any where the list cannot be used. None where some can be in a place that this command did
    not look at."""
    if not (ring_.place or ring_.listed):
        return None
    noted, unused = _deletions(dirs)
    if unused:
        return [one.path for one in (*_files(found, Class.RECORDINGS), *ring_.outside)]
    return [str(one.path) for entry, those in _unfinished(dirs, noted)
            for one in (*those, *deletions.windows(dirs, entry, those))]


def _without(found: Iterable[Entry], *groups: Group | None) -> list[Entry]:
    but = {one.path for group in groups if group for one in group.files}
    return [one for one in found if one.path not in but]


def _kept(dirs: paths.Dirs, found: Iterable[Entry], ring_: Ring,
          undelivered: Iterable[Undelivered],
          *lasting: Group | None) -> list[tuple[Thing, Group | None]]:
    """What stays unless the person says otherwise, each with its files. What is a part of
    something that is named already has none. `lasting` are the notes about the ring and the list of
    deletions, where they stay."""
    passes = _grouped(_files(found, Class.PASSES), lambda one: (
        "what the passes of installed packages keep", str(_passes(dirs))))
    parts = [one.thing() for one in undelivered]
    return [*((group.thing, group) for group in _recorded(dirs, found, ring_)),
            *((replace(part, what=f"among them {part.what}"), None) for part in parts),
            *((group.thing, group) for group in (
                *filter(None, lasting), *_settings(found), *passes))]


# -- a Mac's application -----------------------------------------------------------------------

IDENTIFIER = "tech.jobos.recorder"
"""By which macOS knows the helper application."""


def _forget() -> list[tuple[str, ...]]:
    """What has macOS forget which permissions it gave the helper application. Without the
    identifier, or with an empty one in its place, `tccutil` takes the permission from every
    application of the account."""
    return [("tccutil", "reset", service, IDENTIFIER) for service in (
        "ScreenCapture", "Microphone", "AppleEvents", *private_mac.permission().kept)]


FORGET_NOTES = ("defaults", "delete", IDENTIFIER)
"""What removes the application's own preferences, in which it notes that it has asked before."""

_NO_NOTES = re.compile(rf"{re.escape(IDENTIFIER)}\W*not found")
"""What `defaults` says where it finds no such preferences. macOS 27.2 has the identifier between
quotation marks there, and an older one in round brackets."""


def _applications() -> Path | None:
    """The directory of this account in which the helper application is built. None on another
    system, and where it is the Mac's own directory of applications under another name."""
    if autostart._system() != "darwin":
        return None
    directory = macos_build.place().parent
    real = Path(os.path.realpath(directory))
    of_the_mac = any(paths.is_one_place(one, macos.app_dirs()[1])
                     for one in (real, *real.parents))
    return None if of_the_mac else directory


def _application() -> Path | None:
    """The helper application where `jobos client helper build` puts it, if it is there and is
    JobOS's own. A link is a person's, and what one in the application leads to tells nothing."""
    directory, place = _applications(), macos_build.place()
    if directory is None or not own_files.of_this_account(place, stat.S_ISDIR):
        return None
    held = place / "Contents"
    ours = (not any(map(own_files.is_link, (held, held / "Info.plist")))
            and macos_build.identifier(place) == IDENTIFIER)
    return place if ours else None


_OUT = r"out/JobOS\.app/Contents"
_FILE_OF_A_BUILD = re.compile("|".join([
    *map(re.escape, (*macos_build.SOURCES, *macos_build.EARLIER_SOURCES)),
    rf"{_OUT}/Info\.plist", rf"{_OUT}/Resources/JobOS\.icns",
    rf"{_OUT}/MacOS/JobOS(?:\.\w+)?", rf"{_OUT}/_CodeSignature/CodeResources"]))
_DIRECTORY_OF_A_BUILD = re.compile(
    rf"out|out/JobOS\.app|{_OUT}|{_OUT}/MacOS|{_OUT}/Resources|{_OUT}/_CodeSignature")
"""What `macos_build.build` and its script make in the directory of a build, up to the moment in
which the application is taken out of it."""


def _builds() -> tuple[list[Path], list[str]]:
    """What builds of the application left that were ended, beside its place: the directories in
    which nothing is but what a build makes, and in sentences those that stay, because a person's
    application or something else is in them."""
    directory, goes, stays = _applications(), [], []
    for path in own_files.readable(directory, _BUILD) if directory else []:
        if not own_files.of_this_account(path, stat.S_ISDIR):
            continue
        more = _not_of_a_build(path)
        if not more:
            goes.append(path)
            continue
        why = ("`replaced` in it is the application that was there before" if "replaced" in more
               else f"no build makes {_named(more)} in it")
        stays.append(f"{path}, which a build of the application left when it was ended, stays as "
                     f"it is: {why}.")
    return goes, stays


def _not_of_a_build(directory: Path) -> list[str]:
    """What is in the directory of a build and no build makes, by its path in there. What cannot be
    looked at is such a thing."""
    found: list[str] = []

    def refused(error: OSError) -> None:
        found.append(os.path.relpath(error.filename, directory))

    for at, below, names in os.walk(directory, onerror=refused):
        for name, form in [*((name, _DIRECTORY_OF_A_BUILD) for name in [*below]),
                           *((name, _FILE_OF_A_BUILD) for name in names)]:
            path = Path(at, name).relative_to(directory).as_posix()
            if own_files.is_link(Path(at, name)) or not form.fullmatch(path):
                found.append(path)
                if name in below:
                    below.remove(name)
    return sorted(found)


def _about_application(settings: dict | None) -> list[Thing]:
    application, (left, _) = _application(), _builds()
    said = []
    if application is not None:
        noted = "" if _of_jobos(settings) else ", with what macOS allows it and what it has noted"
        name = f"the application {application.name}"
        said.append(Thing(f"{name}{noted}", application.parent, _size(_files_in(application)),
                          name))
    if left:
        said.append(Thing("what was left of a build of the application", left[0].parent,
                          sum(_size(_files_in(path)) for path in left)))
    return said


def _extension() -> Path | None:
    """Where the extension of GNOME is that JobOS has installed. None where it is not."""
    if autostart._system() != "linux":
        return None
    place = gnome_extension.place()
    return place if place.is_dir() else None


def _about_extension() -> list[Thing]:
    place = _extension()
    return [Thing(f"{EXTENSION}, with its entry in GNOME's settings", place,
                  _size(_files_in(place)), EXTENSION)] if place else []


def _about_rule(dirs: paths.Dirs) -> list[Thing]:
    return [Thing(f"JobOS's change to {RULE}: it is on again then")] \
        if plasma.switched_off(dirs) else []


def _other_applications(settings: dict | None) -> list[Path]:
    """The helper applications that JobOS did not put where they are, or that are not its own. No
    step of this command touches one, wherever it is."""
    if autostart._system() != "darwin":
        return []
    named = (settings or {}).get("app")
    places = [directory / macos.BUNDLE for directory in macos.app_dirs()]
    if isinstance(named, str) and os.path.isabs(named):
        places.append(macos.bundle(named) or Path(named))
    ours, found = _application(), []
    for place in places:
        known = [*found, *([ours] if ours and not own_files.is_link(place) else [])]
        if os.path.lexists(place) and not any(paths.is_one_place(place, one) for one in known):
            found.append(place)
    return found


def _of_jobos(settings: dict | None) -> list[Path]:
    """Those of them that macOS takes for JobOS's application: what it allows one of them, and what
    one notes, is every one's."""
    ours = _application()
    return [place for place in _other_applications(settings)
            if macos_build.identifier(place) == IDENTIFIER
            and not (ours and paths.is_one_place(place, ours))]


def _allowed_still(settings: dict | None) -> list[str]:
    """What there is to say, where JobOS's application goes, of what macOS goes on allowing."""
    others = _of_jobos(settings) if _application() else []
    if not others:
        return []
    lines = _and(f"`{' '.join(words)}`" for words in (*_forget(), FORGET_NOTES))
    return [f"What macOS allows JobOS's application, and what that has noted, stays, because "
            f"{_and(map(str, others))} {'has' if len(others) == 1 else 'have'} the same "
            f"identifier. {lines} take it back from each of them."]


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
        return replace(tool, stays=_sentence(f"{keeps}{error}"), waits="Once uv works again")
    if tools and hermes._same(Path(tools, TOOL), tool.directory):
        return tool
    return replace(tool, stays=f"JobOS runs from {tool.directory}, and uv keeps its tools in "
                               f"{tools or 'a place that it did not name'}.")


def _tool_stays(tool: Tool) -> str:
    """What the person reads of a tool that uv does not remove."""
    then = f" {tool.waits}, `{_uninstall(tool)}` removes it." if tool.waits else ""
    return f"{tool.stays} It is left as it is.{then}"


def _foreign(dirs: paths.Dirs, settings: dict | None, roles: Iterable[Role],
             agents: Iterable[dict], tool: Tool) -> tuple[str, ...]:
    """What is on this computer and is not JobOS's to remove, though JobOS works with it."""
    said = [name for name in ("uv", "ffmpeg") if (found := program(name))
            and Path(found[0]).parent != dirs.state / programs.FETCHED]
    if program("hermes") or list(agents):
        said.append("Hermes")
    if program("chrome-use"):
        said.append("chrome-use")
    if _lingers(roles):
        said.append("the setting by which your programs run without a login (Hermes, another "
                    "program or you switched it on, and `loginctl disable-linger` switches it off)")
    said += [f"the application {place}" for place in _other_applications(settings)]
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
    elif system == "darwin" and (started or _application() is not None):
        said.append((
            "rows of JobOS in System Settings",
            "System Settings can go on listing JobOS under Privacy & Security and, for what "
            "started at login, under General, Login Items. There a row is selected and removed "
            "with the minus sign. A recorder that was started in a terminal has recorded with the "
            "terminal's permissions, which are the terminal's and stay."))
        if any(role.name == "icon" for role in roles):
            said.append((
                "your answer to whether JobOS may give notifications",
                "macOS remembers whether JobOS may give notifications, and does not ask again when "
                "JobOS is installed anew."))
    return said


def _lingers(roles: Iterable[Role]) -> bool:
    """Whether systemd keeps the programs of this account running when the person logs out, which
    `jobos server autostart on` advises and `hermes gateway install` switches on."""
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
            return None, [_sentence(
                f"Which computers are paired with this server could not be read: {error}")]
    return None, [f"Whether other computers are paired with this server is not told here: {why}. "
                  f"`{_jobos('server', 'clients')}` lists each one that is. Another computer on "
                  "that list goes on recording after this and can no longer deliver. `jobos client "
                  "leave` ends that, typed on that computer and not on this one."]


def _is_own_server(dirs: paths.Dirs, known: pairing.Pairing, computers: list[dict] | None,
                   found: Iterable[Entry]) -> bool:
    """Whether this computer is paired with the server of this home. Where the records of that one
    are not read, the pairing is held against what it wrote elsewhere: the directory in which it
    keeps what this computer delivered, and where it says that it listens."""
    if computers is not None:
        return any(row["id"] == known.client for row in computers)
    if any(known.client in Path(one.path).parts for one in found):
        return True
    try:
        wrote, there = files.read_json(running.state_file(dirs)), urlsplit(known.server)
        port = there.port or {"https": 443}.get(there.scheme, 80)
    except (OSError, ValueError):
        return False
    return (isinstance(wrote, dict) and wrote.get("port") == port and there.hostname in (
        "localhost", "127.0.0.1", "::1", wrote.get("host"), socket.gethostname().lower()))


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
            "recording after this and can no longer deliver. `jobos client leave` ends that, typed "
            f"on {'that computer' if len(names) == 1 else 'each of them'} and not on this one."]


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
        # Whatever ends a role or looks for one reads the variable again, and by then this command
        # is in another directory (`_remove`), from which a path that is not whole leads elsewhere.
        os.environ["JOBOS_HOME"] = str(Path(os.environ["JOBOS_HOME"]).expanduser().absolute())
    try:
        plan = look(paths.dirs(), (*(["--keep-tool"] if args.keep_tool else []),
                                   *(["--delete-data"] if args.delete_data else [])))
        for line in _told(plan, args.delete_data, args.keep_tool):
            terminal.say(line)
        if not plan.set_up and not _tool_goes(plan, args.keep_tool):
            return 0
        if _nothing_goes(plan, args.keep_tool, args.delete_data):
            terminal.say(NOTHING + (
                f" Once what stands above is put right, {_go_on(plan.typed)} goes on."
                if plan.waits else
                f" {_go_on(plan.typed, '--delete-data')} deletes {_and(plan.data)}."
                if plan.data else ""))
            return 1 if plan.waits else 0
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
    if delete and not args.delete_data:
        # A run that finds nothing but recordings asks nothing. So the line to go on with says it.
        plan = replace(plan, typed=(*plan.typed, "--delete-data"), agreed=True)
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
    what = "this JobOS" if plan.other else "JobOS"
    return f"Remove {what}: {_and(dict.fromkeys(names))}?" if names else f"Remove {what}?"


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


def _nothing_goes(plan: Plan, keep_tool: bool, delete: bool) -> bool:
    """Whether the plan names nothing that goes with a yes. Then nobody is asked for one, and
    nothing changes. Either all that is there cannot go now, and the plan says what keeps it, or
    JobOS is gone but for what a person has kept, which `--delete-data` deletes."""
    return not (plan.removed or _tool_goes(plan, keep_tool) or delete and plan.data)


def _tool_goes(plan: Plan, keep: bool) -> bool:
    return not (keep or plan.tool.stays or plan.sharing or plan.stuck or plan.held
                or plan.untold)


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
        what = "this JobOS" if plan.other else "JobOS"
        said = [f"{_capital(what)} will be removed from this computer:", *map(_item, goes)]
        if not goes:
            said = [f"Nothing of {what} can be removed from this computer now." if plan.waits else
                    f"Nothing of {what} runs on this computer or starts at login."]
        if plan.other:
            said += [f"This stays for {plan.other}:", *(_item(str(one)) for one in plan.shared)]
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
        said += [f"This stays for {plan.sharing}:", *(_item(str(one)) for one in (
            *(() if plan.other else plan.shared), _about_tool(plan.tool, False)))]
    elif plan.untold and not keep_tool:
        said.append(_for_untold_agents(plan.tool, _go_on(plan.typed)))
    return said


def _for_untold_agents(tool: Tool, again: str, shared: bool = False) -> str:
    """Why the tool stays for agents, with the line that goes on (`_go_on`) and the one that removes
    it, unless it is `shared`."""
    return ("The tool stays, because it could not be told whether every Hermes agent that has "
            f"JobOS's plugin was found, and {again} looks for them again."
            + ("" if shared else f" `{_uninstall(tool)}` removes it."))


def _about_tool(tool: Tool, goes: bool = True) -> Thing:
    beside = f" with {_and(tool.beside)}, installed beside it" if tool.beside else ""
    if goes and autostart._system() == "win32":
        beside += ", with a line that you run at the end"
    return Thing(f"JobOS itself, the tool `{TOOL}` of uv{beside}", tool.directory,
                 _size(_files_in(tool.directory)))


# -- the removal ---------------------------------------------------------------------------------

@dataclass
class Report:
    """What became of the removal, in sentences for the person."""

    others: str = field(default="", compare=False)
    """For whom what all homes share stays, as the last look for another home said."""
    removed: list[str] = field(default_factory=list)
    kept: list[str] = field(default_factory=list)
    left: list[str] = field(default_factory=list)
    """What could not be removed, each with how to remove it by hand. As long as there is one, the
    tool stays: it is what goes on with the rest."""
    server: list[str] = field(default_factory=list)
    """What the server keeps of this computer."""
    own_server: list[str] = field(default_factory=list)
    """The same of the server of this home. It is said no more once its records are deleted."""
    untold: str = ""
    """That sentence among these which says that it could not be told of the leaving. It ends with a
    command, which nobody can type once the tool is gone."""
    foreign: list[str] = field(default_factory=list)
    """What is still in JobOS's directories and not JobOS's."""
    needed: list[Path] = field(default_factory=list)
    """What a step that failed has to find again when the command is run once more: a file, or a
    directory with all that is in it. It stays, whatever was answered."""
    unheld: Unheld | None = None
    """Why the recorder was not ended (`_end_recorder`)."""
    unkept: str = ""
    """Why it could not be noted that no later pairing sends what is in the ring, as the end of a
    sentence (`_keep_the_ring`)."""
    taken: set[str] = field(default_factory=set)
    """The names of the recordings in the ring that a server has, by the note on this computer and
    by what it took from this command. That note cannot always be written, or be kept."""


def _remove(plan: Plan, delete: bool, keep_tool: bool, terminal: Terminal) -> int:
    """Remove what `plan` names, step by step, and say what became of it. `delete` is whether the
    recordings, the records and the settings go as well. Returns the status of the command, unless
    this process goes on as uv, which removes the tool."""
    report, tool_goes, asked = Report(plan.sharing), False, delete
    delete = delete and not plan.held
    with contextlib.suppress(OSError):
        # The directory in which the command was started can be one of those that go. Windows does
        # not remove one in which a program is, and uv does not run in one that is gone.
        os.chdir(Path.home())
    if plan.other:
        return _remove_beside(plan, report, keep_tool, terminal)
    # Whatever was answered, the recordings stay where the plan says that the pairing does, and
    # where their place is not known. None is delivered where nobody can tell which may not be.
    keeps = not delete or bool(plan.stuck or plan.unused) or plan.ring.place is None
    held = contextlib.ExitStack()
    try:
        plan = replace(plan, blocked=_note_the_ends(plan))
        still = _end_recorder(plan, keeps, report, terminal, held)
        has_left = _leave(plan, delete, report, terminal)
        still |= _end_server(plan, has_left, report, terminal)
        if icon.has_face():
            still |= _end_roles(plan, report, terminal, ("icon",))
            if "icon" not in still:
                _remove_name(report)
        _end_reader(plan, report)
        _remove_application(plan, report, still)
        _remove_extension(plan, report, still)
        _put_rule_back(plan, report, still)
        _leave_agents(plan, report, terminal)
        _take_entries_out(plan, report, terminal)
        if has_left and not still:
            # An agent can take minutes, in which somebody can have started a role again.
            with autostart.still_waiting(
                    terminal.say, "Still looking whether something of JobOS was started again",
                    len(_roles()) * ASK_SECONDS):
                still = _end_roles(plan, report, terminal)
        if has_left and not still:
            terminal.say("Removing the files.")
            if _remove_files(plan, delete, report):
                plan = _as_typed(plan)
        else:
            there = [str(one) for one in dict.fromkeys(_three(plan.dirs)) if one.exists()]
            went = _went_with_the_pairing(plan, delete)
            report.removed += went
            if there:
                but = (", with everything else that is in them" if went or has_left and plan.known
                       else " as they are")
                report.kept.append(f"JobOS's directories stay{but}: {_and(there)}.")
            outside = [one for one in plan.ring.outside if os.path.lexists(one.path)]
            if asked and has_left and (said := _not_deleted(plan, still)):
                report.kept.append(said)
            elif outside:
                report.kept.append(f"The {_recordings(len(outside))} in {plan.ring.place} "
                                   f"{'stays' if len(outside) == 1 else 'stay'} as well.")
            report.kept += _ring_stays(plan.ring)
            report.kept += [f"{_capital(one.what)} stay in {one.path}."
                            for one in _about_temporary(plan.agents)]
        _started_since(plan, still, has_left and not still, report)
        if "the records" in plan.data:
            report.kept.append("A picture that was saved with `jobos server frame` is where the "
                               "person who saved it had it written. JobOS keeps no list of them.")
        tool_goes = _may_remove_the_tool(plan, keep_tool, report)
    except KeyboardInterrupt as pressed:
        print()         # below the sign that the terminal wrote for the Ctrl-C
        _let_go(pressed)
        report.left.append(f"The command was ended before it was done. {_again(plan)}")
    except OSError as error:
        # Every step notes what is refused in it. This is for what none of them expects: the person
        # still reads what was done, and the tool stays.
        report.left.append(f"The command could not go on: {_why(error)}. {_again(plan)}")
    finally:
        held.close()
    if report.unkept and (_in_the_ring(plan) or plan.ring.place is None):
        # Also where the command was ended before it was done. Nothing of it is left to do there, so
        # this does not hold up the tool.
        report.kept.append("A later pairing for the same job on the same server sends what is in "
                           f"{plan.ring.place or 'the directory of the recordings'}. That it is "
                           f"kept could not be noted: {report.unkept}.")
    return _close(plan, report, tool_goes, terminal)


def _remove_beside(plan: Plan, report: Report, keep_tool: bool, terminal: Terminal) -> int:
    """`_remove` for a home that is another JobOS's as well (`Plan.other`): the roles that are this
    one's end, what starts them goes, its entries leave the AI agents, and the tool goes. Nothing
    else is touched, whatever was answered: the other one goes on with the same files, and with the
    same pairing."""
    tool_goes = False
    try:
        _end_roles(plan, report, terminal)
        _take_entries_out(plan, report, terminal)
        report.kept.append(f"This stays for {plan.other}: {'; '.join(map(str, plan.shared))}.")
        tool_goes = _may_remove_the_tool(plan, keep_tool, report)
    except KeyboardInterrupt as pressed:
        print()         # below the sign that the terminal wrote for the Ctrl-C
        _let_go(pressed)
        report.left.append(f"The command was ended before it was done. {_again(plan)}")
    except OSError as error:
        report.left.append(f"The command could not go on: {_why(error)}. {_again(plan)}")
    return _close(plan, report, tool_goes, terminal)


def _close(plan: Plan, report: Report, tool_goes: bool, terminal: Terminal) -> int:
    """Say what became of the removal, and have uv remove the tool where that goes. Returns the
    status of the command, unless this process goes on as uv."""
    by_hand = tool_goes and autostart._system() == "win32"
    for line in _summary(plan, report, tool_goes, by_hand):
        terminal.say(line)
    if tool_goes and not by_hand:
        command = [*plan.tool.uv, "tool", "uninstall", TOOL]
        try:
            _become(command, f"This {GONE}" if plan.other else GONE)
        except OSError as error:
            print(f"jobos: {command[0]} could not be started: {_why(error)}. "
                  f"`{_uninstall(plan.tool)}` removes the tool.", file=sys.stderr)
            return 1
    return 1 if report.left else 0


def _let_go(pressed: KeyboardInterrupt) -> None:
    """Drop what was at work when the person pressed Ctrl-C, without a word of Python's about it. An
    answer of a server that Python had begun to read is an object without its file then, and Python
    prints a traceback where such a one goes. What was done is in the summary."""
    told = sys.unraisablehook
    sys.unraisablehook = lambda _: None
    try:
        traceback.clear_frames(pressed.__traceback__)
    finally:
        sys.unraisablehook = told


def _go_on(typed: Iterable[str], *more: str) -> str:
    """The line with which a person goes on once this command has ended: with the options that they
    had `typed`, so that it does no less and no more than was asked for, and with `more`. A `--yes`
    is not repeated, because the next plan can name something else."""
    return f"`{_jobos('uninstall', *dict.fromkeys((*typed, *more)))}`"


def _as_typed(plan: Plan) -> Plan:
    """The plan with the options that the person typed. A yes to the second question was for what
    that had named. Where something else has come, the line to go on with does not say it."""
    return replace(plan, typed=plan.typed[:-1], agreed=False) if plan.agreed else plan


def _again(plan: Plan) -> str:
    """What a further run does. It cannot make up for what is gone without its step being done: a
    pairing that is forgotten is not there to be ended."""
    return f"Run again, {_go_on(plan.typed)} removes what is still there."


def _may_remove_the_tool(plan: Plan, keep_tool: bool, report: Report) -> bool:
    """Whether the tool goes. It is the last thing that does, because it is what a further
    `jobos uninstall` goes on with, and it is every home's. The line that removes one that stays
    is given only where no other JobOS uses it."""
    # uv can be gone since the plan was made, or be one that does not answer any more.
    tool = plan.tool if plan.tool.stays else _as_uv_says(plan.tool)
    if tool.stays:
        # Where the plan has said that it goes, the person has not got what they agreed to.
        (report.left if _tool_goes(plan, keep_tool) else report.kept).append(_tool_stays(tool))
        return False
    shared_with = _shared_with(plan, report)
    removes = "" if shared_with else f" `{_uninstall(plan.tool)}` removes it"
    if keep_tool:
        report.kept.append("The tool stays, as `--keep-tool` says." + (removes and f"{removes}."))
    elif report.left:
        report.left.append(f"The tool stays, so that {_go_on(plan.typed)} can go on once what is "
                           "named here is put right."
                           + (removes and f"{removes} without that."))
    elif plan.untold:
        report.kept.append(_for_untold_agents(
            plan.tool, _go_on(plan.typed), bool(shared_with)))
    elif shared_with:
        report.kept.append(f"The tool stays for {shared_with}.")
    else:
        return True
    return False


def _uninstall_lines(tool: Tool) -> list[str]:
    """The line with which a person has uv remove the tool. It names the uv that was found, if one
    was: a terminal can find another one, or none. It also names the directories where uv keeps
    this JobOS, unless uv looks there by itself (`about.named_places`). In PowerShell each of them
    is set in a line of its own, as `jobos update` has it.

    The files that can stand for `jobos.exe` (`app_control`) go in the same line, once uv has
    removed the tool. Where uv fails, `jobos uninstall` can be typed again."""
    windows = autostart._system() == "win32"
    called = "uv" if not tool.uv else (
        "& " + about.for_powershell(tool.uv[0]) if windows else _quoted(*tool.uv))
    line = f"{called} tool uninstall {TOOL}"
    places = about.named_places()
    if windows:
        beside = app_control.standing()
        line += f"; if ($?) {{ {_by_hand(*beside)} }}" if beside else ""
        return [*about.powershell_lines(places), line]
    return [" ".join([*(f"{name}={_quoted(place)}" for name, place in places.items()), line])]


def _uninstall(tool: Tool) -> str:
    """The same in one line, for a sentence."""
    return "; ".join(_uninstall_lines(tool))


def _become(command: list[str], gone: str = GONE) -> None:
    """Have this process go on as uv. A program that runs from the tool's environment cannot remove
    it, and once this one is another it runs from there no longer.

    uv tells of the tool alone, and in a window of ordinary height the summary is out of sight by
    then. So this process goes on as a shell, which starts uv and, where that has ended well, says
    that JobOS is `gone`. The status is that of uv. Raises `OSError` where uv cannot be started."""
    sys.stdout.flush()
    sys.stderr.flush()
    if os.access(SHELL, os.X_OK) and os.access(command[0], os.X_OK):
        command = [SHELL, "-c", f'"$@" && echo "{gone}"', TOOL, *command]
    with programs.as_the_person():
        os.execve(command[0], command, _for_uv())


def _summary(plan: Plan, report: Report, tool_goes: bool, by_hand: bool) -> list[str]:
    """What the person reads at the end, line by line. It is said before the tool goes, because
    nothing can be said afterward. `by_hand` is whether the person has to remove the tool."""
    if report.left:
        said = ["JobOS is not wholly removed from this computer."]
    elif report.others:
        said = ["This JobOS is removed from this computer. What it shares with another one stays."]
    else:
        what, stays = (("This JobOS", " What it shares with another one stays.") if plan.other
                       else ("JobOS", ""))
        said = [f"{what} is removed from this computer, but for its tool, which "
                + ("stays." if not tool_goes else "the last line removes." if by_hand
                   else "uv removes now.") + stays]
    foreign = [f"{', '.join(plan.foreign)}."] if plan.foreign else []
    # Once the tool is gone nobody types a command of JobOS here.
    own_server = ["The server could not be told. Its records stay on this computer and still list "
                  "it as paired." if tool_goes and one == report.untold else one
                  for one in report.own_server]
    for heading, sentences in (("Removed:", report.removed), ("Kept:", report.kept),
                               ("Could not be removed:", report.left),
                               ("What the system keeps:", [how for _, how in plan.system]),
                               ("What the server keeps of this computer:",
                                [*report.server, *own_server]),
                               ("Not JobOS's, and left:",
                                [*foreign, *report.foreign, *_places_of_uv(plan.tool),
                                 *(_caches_of_macos() if plan.built else ()),
                                 *_speech_models(plan.models)])):
        if sentences:
            # A step that is done a second time can meet the same thing in the same way again.
            said += [heading, *map(_item, dict.fromkeys(sentences))]
    if not tool_goes:
        return said
    said.append("An AI agent to which you gave `jobos mcp` yourself keeps the entry for it in its "
                "own settings. Without the tool the entry starts nothing. Take it out there.")
    if by_hand:
        lines = _uninstall_lines(plan.tool)
        these = "" if len(lines) == 1 else (f" these {('two', 'three')[len(lines) - 2]} lines, one "
                                            "after the other in PowerShell")
        said.append("One thing is left to run, because Windows removes no program that is running. "
                    "Close each AI agent that has the tools of JobOS first: as long as it is open, "
                    f"it keeps a `python.exe` in {plan.tool.directory} running. Then run{these}:")
        return [*said, *(f"    {line}" for line in lines)]
    # uv can have removed a part of the tool when it breaks off, and with it what this command is.
    return [*said, "The last step is uv's, which removes the tool now. If it breaks off, the "
                   f"`{TOOL}` command may no longer start. `{_uninstall(plan.tool)}` then removes "
                   "what is left of the tool."]


def _places_of_uv(tool: Tool) -> list[str]:
    """Where uv keeps what is its own, as uv names it, and on Windows the Python on which JobOS ran
    where that is another one: `install.ps1` can have brought it (`app_control`)."""
    asked = [(what, _last_line(_ask("uv", *words, "dir", start=tool.uv))) for what, words in (
        ("its tools", ("tool",)), ("the Pythons that it has fetched", ("python",)),
        ("its downloads", ("cache",)))]
    named = [f"{what} in {where}" for what, where in asked if where]
    said, pythons = [f"uv keeps {_and(named)}."] if named else [], asked[1][1]
    if autostart._system() == "win32" and pythons and not _inside(
            Path(sys.base_prefix), Path(pythons)):
        said.append(f"The Python in {sys.base_prefix}, on which JobOS ran, stays, because other "
                    "programs may use it. Where none does, remove it in the settings of Windows, "
                    "among the installed apps.")
    return said


def _caches_of_macos() -> list[str]:
    """What macOS keeps because of the helper application, in the directory for the caches of this
    account. The modules of the compiler can be more than all that JobOS and uv have brought, and a
    program that the person builds uses them too."""
    caches, said = _last_line(_ask("getconf", "DARWIN_USER_CACHE_DIR")), []
    for name, words in (
            ("clang", "Apple's Swift compiler, which built the application, keeps modules in {}. "
                      "Every program that is built in Swift on this Mac uses them, so they stay."),
            (IDENTIFIER, "macOS keeps a cache for the graphics of the application in {}. Nothing "
                         "that was recorded is in it. If you want it gone, delete that "
                         "directory.")):
        kept = Path(caches, name)
        if caches and own_files.of_this_account(kept, stat.S_ISDIR):
            said.append(words.format(f"{kept}, {describe.size(_size(_files_in(kept)))}"))
    return said


def _places_of_models(dirs: paths.Dirs) -> tuple[Path, ...]:
    """Where the package that fetches the models for the words of calls keeps the one that the
    settings of this home's server name, the one that `jobos words install` fetches where they name
    none, and the one with which a call is heard while it goes on (`jobos.server.live_model`).
    Nothing where this home has no server."""
    if not os.path.lexists(server_run.store_path(dirs)):
        return ()
    settings: dict = {}
    with contextlib.suppress(OSError):
        settings = server_run.settings(dirs)
    named, live = (engines.FasterWhisper(engines.options(one)).model
                   for one in (settings, live_hearing.chosen(settings)))
    return tuple(map(words._model_folder, (named, engines.MODEL, live)))


def _speech_models(places: Iterable[Path]) -> list[str]:
    """Which of these models are there. One can be more than all that JobOS and uv have brought,
    and another program that uses such a model finds it at the same place."""
    said = []
    for place in places:
        found = list(_files_in(place))
        beside = _linked_beside(place, found)
        if not (size := _size([*found, *beside])):
            continue
        where, those = f"{place}, {describe.size(size)}", ""
        if beside:
            part, those = (("a part", " and that file") if len(beside) == 1 else
                           ("parts", " and those files"))
            where = (f"{place}, and {part} of it in {_and(map(str, beside))}, "
                     f"{describe.size(size)} together")
        said.append(f"The speech model for the words of calls is in {where}. Another program can "
                    f"use it too, so it stays. If none does, delete that directory{those}.")
    return said


def _linked_beside(directory: Path, found: Iterable[str]) -> list[Path]:
    """The files to which the links among `found`, the files of a model's directory, lead within
    the cache that holds the directory. The package that fetches the models can keep a large file
    there once for all of them, and has only a link to it in the directory. What lies outside of
    the cache is a person's own and not told."""
    cache = directory.parent
    ends = {Path(os.path.realpath(path)) for path in found if os.path.islink(path)}
    return sorted(cache / one.relative_to(os.path.realpath(cache)) for one in ends
                  if _inside(one, cache) and not _inside(one, directory) and one.is_file())


def _item(text: str) -> str:
    """`text` as an item below a heading. In a terminal it is broken between two words and goes on
    farther in. What stands between backticks is there to be copied and stays in one row."""
    if not sys.stdout.isatty():
        return f"  {text}"
    whole = re.sub("`[^`]*`", lambda found: found[0].replace(" ", "\0"), text)
    room = max(20, shutil.get_terminal_size().columns - 1)
    return textwrap.fill(whole, room, initial_indent="  ", subsequent_indent="    ",
                         break_long_words=False, break_on_hyphens=False).replace("\0", " ")


def _sentence(said: str) -> str:
    """`said` as a sentence that another can follow. It ends with the words of the system or of
    another program, which have a full stop at their end or have none."""
    said = said.rstrip()
    return said if said.endswith((".", "!", "?")) else f"{said}."


def _why(error: Exception) -> str:
    """What the person is told of an error, without a full stop: the path that the system refused
    and its own words, where there is a path."""
    refused = paths.refused(error) if isinstance(error, OSError) else None
    return str(refused or getattr(error, "strerror", None) or error).rstrip(".")


# The pairing

def _at(path: Path, error: OSError) -> str:
    """`_why` of an error of a file at `path`, which a refused lock does not name."""
    return paths.refused(error) or f"{path} cannot be used: {_why(error)}"


def _note_the_ends(plan: Plan) -> str:
    """Write down of each deletion that reached to the present that it ends when it was asked for
    (`_deletions`), before anything is delivered and before a server is asked for it. Of a finished
    one it is written down where something of it is here again, as from a disk that was away, and
    where something can be while its server has still to do its part (`_unfinished`). The list drops
    one of which nothing is here once the server has done that, and the recordings go only after
    that. Returns what keeps the list from being written, which a look does not always tell. The
    lock on it is tried for the other deletions too: a recording that goes is noted there."""
    if plan.stuck or plan.blocked or plan.unused:
        return plan.blocked
    try:
        noted = deletions.entries(plan.dirs)
        again = [one.id for one, held in _unfinished(plan.dirs, noted)
                 if not one.here and (held or one.request == deletions.WAITING)]
        for one in noted:
            deletions.note(plan.dirs, one, **({"last": one.asked} if one.last is None else {}),
                           **({"here": True} if one.id in again else {}))
    except OSError as error:
        return _at(deletions.deletions_file(plan.dirs), error)
    return ""


def _leave(plan: Plan, delete: bool, report: Report, terminal: Terminal) -> bool:
    """End the pairing of this computer, as `jobos client leave` does, while a server on this
    computer still runs. Returns whether that is done. Where it is not, the files that say what
    waits for the server have to stay.

    The last recordings are delivered first, now that the recorder has ended and closed them. With
    `delete` what the server has then leaves the ring, as in a leaving of its own. Without it no
    recording leaves this computer's ring. Nothing is delivered from a ring whose place is not
    known, or where the list of deletions cannot be used.

    Beside a recorder that has not ended, or of which that cannot be told, nothing can be
    delivered, and the pairing stays: what the plan says of the recordings is done when the
    recorder has ended and the command goes on.

    A server that is away, or that does not take a deletion, keeps nobody from leaving. What it was
    not told is said.

    What is in the ring when the pairing goes is kept from every later one (`_keep_the_ring`). Where
    the pairing had ended before, that is done at once, unless a recorder still runs."""
    stuck = plan.stuck or report.unheld and _stuck(
        plan.dirs, plan.known, report.unheld, plan.typed)
    if not stuck and plan.known and _running("client", plan)[0] is not False:
        stuck = _waits_for_the_recorder(plan, delete)
    if stuck:
        report.left.append(stuck)
        return False
    def still_there(undone: Iterable[deletions.Deletion]) -> None:
        for one in undone:
            said = describe.undeleted([replace(one, here=False)], time.time())
            if plan.own_server and one.server == plan.known.server:
                # Its owner reads this, and deletes nothing with JobOS once the tool is gone.
                report.own_server += [line.replace(
                    deletions.OWNERS, "is with the records on this computer") for line in said]
            else:
                report.server += said

    if plan.ring.place:
        # On a full disk the note that says so goes with the pairing (`_keep_the_ring`).
        report.taken |= client_run.delivered(pairing.ring_dir(plan.dirs),
                                             client_run.uploaded_file(plan.dirs))
    if plan.known is None and _running("client", plan)[0] is False:
        try:
            _keep_the_ring(plan.dirs)
        except OSError as error:
            report.unkept = _why(error)
    if plan.known is None and (plan.blocked or not plan.waiting):
        still_there(replace(one, request=deletions.CLOSED, reason=deletions.UNPAIRED,
                            closed=int(time.time())) for one in plan.waiting if one.answer is None)
        return True
    of_the_server = report.own_server if plan.own_server else report.server

    try:
        delivers = plan.ring.place is not None and not plan.unused
        offered = client_run.unsent(plan.dirs) if plan.known and delivers else []
        if offered:
            off = plan.own_server and not any(
                role.name == "server" and role.runs is not False for role in plan.roles)
            terminal.say("Offering the last recordings to the server "
                         + ("all the same, because it can run again by now" if off else "first")
                         + f", for at most {leaving.LEAVE_SECONDS} seconds.")
            done = _deliver(plan, delete)
            report.taken.update(done.sent)
            of_the_server.append(_took(offered, done, stay=not delete))
        # What can be delivered is by now, so the leaving delivers nothing itself.
        left = leaving.leave(
            plan.dirs, deliver=lambda _: False, keep_ring=not (delete and delivers),
            keep_list=bool(plan.unused),
            before_it_ends=(lambda: _keep_the_ring(plan.dirs)) if plan.known else None)
    except OSError as error:
        if plan.known is None or _is_paired(plan.dirs):
            # `jobos client leave` would note nothing of what is to become of the ring.
            report.left.append(f"This computer is still paired: {_why(error)}. {_once(error)}, "
                               f"{_go_on(plan.typed)} goes on.")
            return False
        report.removed.append(f"This computer no longer records for {_job(plan.known)}.")
        report.left.append(f"What was noted of the pairing is not all removed: {_why(error)}. "
                           f"{_again(plan)}")
        return False
    if left.known is not None:
        report.removed.append(f"This computer no longer records for {_job(left.known)}.")
        if not plan.own_server:
            report.server.append(f"The server at {left.known.server} keeps the recordings that it "
                                 "has, the name of this computer, and what was read of chats. "
                                 "They are its owner's to delete.")
        said = client_cli._the_server(left.server, left.known.client)
        if said:
            # The line is typed where the server is. Where that is here it is for this home.
            if plan.own_server:
                said = said.replace("`jobos server revoke ", f"`{_jobos('server', 'revoke')} ")
                report.untold = said if left.server == NOT_TOLD else ""
            of_the_server.append(said)
    still_there(left.deletions)
    return True


def _took(offered: list[ring.Segment], done: Pass, stay: bool) -> str:
    """What became of these recordings by the pass that offered them: how many the server took, and
    of how many it had deleted the time and took none. `stay` is whether they stay here, where a
    note says which of them it has."""
    took = [one for one in offered if one.name in done.sent]
    gone = [one for one in offered if one.name in (*done.deleted, *done.undeleted)]
    number, whole = len(offered), _size_of(offered)
    last = "recording" if number == 1 else _recordings(number)
    if len(took) == number:
        said = f"The server took the last {last}, {whole}."
    elif number == 1:
        said = f"The server did not take the last {last}, {whole}."
    elif not took:
        said = f"The server took none of the last {last}, {whole}."
    else:
        said = f"The server took {len(took)} of the last {last}, {_size_of(took)} of {whole}."
    if gone:
        whose = ("Its time" if number == 1 else "Their time" if len(gone) == number
                 else f"The time of {len(gone)} of them")
        said += f" {whose} was deleted there."
    if took and done.unnoted is not None:
        said += (" This could not be noted here"
                 + (", so JobOS can count it later among what no server has" if stay else "")
                 + f": {_why(done.unnoted)}.")
    return said


def _size_of(recordings: Iterable[ring.Segment]) -> str:
    return describe.size(sum(one.size for one in recordings))


def _waits_for_the_recorder(plan: Plan, delete: bool) -> str:
    """That the pairing waits for a recorder which was asked to end and has not, as sentences. When
    this command ends, nothing keeps that recorder from the ring any more, and it removes what it
    has delivered. A person who keeps the recordings has to know that."""
    (unsent, _), again = _unsent(plan.dirs, plan.ring, plan.since), _go_on(plan.typed)
    return (f"This computer stays paired with {_job(plan.known)} until the recorder has ended."
            + (f" {_recordings(len(unsent))} that no server has {_is(unsent)} offered to it when "
               f"{again} goes on." if unsent else "")
            + ("" if delete else " As long as it runs it delivers as before, and what the server "
                                 "has then leaves this computer."))


def _is_paired(dirs: paths.Dirs) -> bool:
    """Whether the pairing is there after a step of its end has failed. One that cannot be read
    is."""
    try:
        return pairing.load(dirs) is not None
    except OSError:
        return True


def _deliver(plan: Plan, delete: bool) -> Pass:
    """Offer the ring to the server, as a recorder does at its end. With `delete` what the server
    has then leaves the ring. Returns what the pass did, however it ended."""
    done = Pass()
    with contextlib.suppress(Unreachable, ServerRefused, OSError):
        if delete:
            client_run.deliver_the_rest(plan.dirs, leaving.LEAVE_SECONDS, done)
        else:
            _send(plan.dirs, plan.known, done)
    return done


def _send(dirs: paths.Dirs, known: pairing.Pairing, done: Pass) -> None:
    """Deliver the ring to the server of `known` and leave it as it is. What a deletion covers is
    not delivered. What the server does not have after that is said with what is kept."""
    api = Api.of(dirs, known)
    try:
        with client_run.ring_kept(dirs):
            client_run.uploader_for(dirs, api).run_once(leaving.LEAVE_SECONDS, quiet=0.0, done=done)
    finally:
        api.close()


# The roles

def _end_recorder(plan: Plan, keeps: bool, report: Report, terminal: Terminal,
                  held: contextlib.ExitStack) -> set[str]:
    """End the recorder, as `_end_roles` does, while it is kept from the ring: at its end it would
    deliver for a time of its own and remove what the server has. So it makes no pass any more, as
    on a computer that is not paired, and the command delivers afterward. A recorder that does not
    end, or not in time, makes none until `held` is closed.

    Where the lock for that cannot be made, a recorder whose recordings stay (`keeps`) is not asked
    to end, and goes on with all that it has (`Report.unheld`). The others all go in any case, so
    it ends without the lock."""
    lock = client_run.kept_dir(plan.dirs) / "recorder.lock"
    if (plan.known is not None and (runs := _running("client", plan)[0]) is not False
            and not any(map(own_files.is_link, (lock, lock.parent)))):
        unheld = plan.unheld or _hold(plan.dirs, held)
        if unheld and keeps:
            report.unheld, (entry, _) = unheld, _at_login("client", plan.dirs)
            report.left.append(_not_ended(report.unheld, runs, entry))
            return {"client"}
    still = _end_roles(plan, report, terminal, ("client",))
    if not still or _running("client", plan)[0] is False:
        held.close()
    return still


def _hold(dirs: paths.Dirs, held: contextlib.ExitStack) -> Unheld | None:
    """Have nothing taken out of the ring until `held` is closed. Returns why that cannot be done,
    where the system refuses the lock. One that is held by another program ends this command: a
    second `jobos uninstall` is at work."""
    try:
        held.enter_context(client_run.ring_kept(dirs))
    except OSError as error:
        if error.errno == errno.EBUSY:
            raise
        refused = error.errno in (errno.EACCES, errno.EPERM, errno.EROFS)
        return Unheld(_at(client_run.kept_dir(dirs), error), dirs.state if refused else None)
    return None


def _end_server(plan: Plan, has_left: bool, report: Report, terminal: Terminal) -> set[str]:
    """End the server, as `_end_roles` does, unless this computer is still paired with it. Whatever
    has kept the pairing, the way on needs a server that answers (`_serves_on`). All that it uses
    stays with it: without a leaving nothing goes from the three directories. `has_left` is what
    `_leave` has returned."""
    if has_left or not (plan.own_server and _is_paired(plan.dirs)):
        return _end_roles(plan, report, terminal, ("server",))
    runs = _running("server", plan)[0]
    # One that has to be started stands above the line that ends the pairing.
    report.left.insert(0 if runs is False else len(report.left),
                       _serves_on(runs, _at_login("server", plan.dirs)[0]))
    return {"server"}


def _end_roles(plan: Plan, report: Report, terminal: Terminal,
               roles: Iterable[str] | None = None) -> set[str]:
    """End these roles of this home, or all of them, and remove what starts them at login. Returns
    those that are still there, because they run or because their entry is there."""
    return {role for role in roles or _roles() if not _end(role, plan, report, terminal)}


def _longest(role: str) -> int:
    """For how many seconds at the most `_end` waits for a role: for its entry to end it, for
    `_stop`, and for the three looks that follow. PowerShell can take `ASK_SECONDS` for each of
    these on Windows, and on the other systems they take no time."""
    stop = {"server": running, "icon": icon}.get(role, client_cli).STOP_SECONDS
    looks = 3 * ASK_SECONDS if autostart._system() == "win32" else 0
    return autostart.longest_stop(role) + stop + GONE_SECONDS + looks


def _end(role: str, plan: Plan, report: Report, terminal: Terminal) -> bool:
    """End one role and look for it again. Returns whether nothing of it is left: what was asked to
    end it can fail and the role be gone, and it can go well and the role still be there. A role of
    which nobody can tell whether it runs is treated as one that does. An entry that this command
    leaves (`_at_login`) can start the role again, so then something of it is left too.

    The command does this a second time before the files go. What was said of the role the first
    time is not said once more, also where somebody had started it again.

    A role whose entry starts another JobOS is that one's and goes on. Where the plan did not know
    it yet, somebody has had the other one take the role over since, which is said."""
    noun, (entry, stays), why = _NOUN[role], _at_login(role, plan.dirs), []
    if other := _another(role) if entry else "":
        if not plan.other:
            report.left.append(f"The entry for the {noun} starts another JobOS now, that of "
                               f"{other}. So the {noun} is left as it is, and all that it uses "
                               "stays.")
        return False
    if link := _stale_link(role):
        _remove_stale_link(link, noun, report)
    ran, _ = _running(role, plan)
    if ran is False and not (entry or stays):
        return True
    if entry or ran is not False:
        terminal.say(f"Removing what starts the {noun} at login." if ran is False else
                     f"Ending the {noun}.")
    with contextlib.nullcontext() if ran is False else autostart.still_waiting(
            terminal.say, f"Still waiting for the {noun} to end", _longest(role)):
        if entry:
            try:
                if role == "client" and not plan.ring.whole:
                    autostart._way(role).remove()       # without a look at the ring for its words
                else:
                    autostart.off(role)
            except (autostart.Unsupported, autostart.Failed, OSError) as error:
                why.append(_why(error))
        if _running(role, plan)[0] is not False:
            why += _stop(role, plan.dirs, plan.ring)
            until = time.monotonic() + GONE_SECONDS
            while _running(role, plan)[0] is not False and time.monotonic() < until:
                time.sleep(0.25)
        (runs, pid), (still, stays) = _running(role, plan), _at_login(role, plan.dirs)
    before = "\n".join(report.removed)
    ended = bool(ran) and f"The {noun} has ended" not in before
    has_ended = [] if ran is False or runs is not False else [
        one for one in [f"The {noun} has ended." if ran else f"The {noun} does not run."]
        if one.rstrip(".") not in before]
    if runs is False and not (still or stays):
        if why:
            # It is gone, and the system may not have taken note of it.
            report.left.append(_sentence(f"Of what started the {noun} at login something may be "
                                         f"left: {'; '.join(why)}"))
        elif not entry or f"{entry} is removed" in before:
            report.removed += has_ended
        else:
            report.removed.append((f"The {noun} has ended, and nothing" if ended else "Nothing")
                                  + f" starts {'it' if ended else f'the {noun}'} at login any "
                                    f"more: {entry} is removed.")
        return True
    report.removed += has_ended
    if entry and not still:
        report.removed.append(f"{_capital(entry)} is removed. It started the {noun} at login.")
    said = []
    if runs:
        said.append(f"The {noun} still runs. End it with Ctrl-C in the terminal that it runs in"
                    + _or_with(role, pid, plan))
    elif runs is None:
        said.append(f"Whether the {noun} runs cannot be told. End it with Ctrl-C in the terminal "
                    "that it runs in." + (
                        f" It says that it does in {running.state_file(plan.dirs)}, and nothing "
                        "answers for it in time. If it does not run, delete that file."
                        if role == "server" else ""))
    if still:
        there = ("is still there" if _starts() is not None else
                 "can still be there, because this system does not say what is")
        said.append(f"What starts the {noun} at login {there}: {still}. {_own_by_hand(role)}")
        if any("connect to" in one and " bus" in one for one in why):
            said.append("They work in a terminal of your desktop, and not where this command ran: "
                        "from there systemd is not reached.")
    if why:
        said.append(_sentence(f"The reason: {'; '.join(why)}"))
    report.left.append(" ".join([*said, *stays, _until(role, _go_on(plan.typed))]))
    return False


def _remove_stale_link(link: Path, noun: str, report: Report) -> None:
    did = f"With that link systemd started the {noun} at login"
    try:
        files.remove(link)
    except OSError as error:
        report.left.append(f"{_at(link, error)}. {did}. `{_by_hand(link)}` removes it.")
    else:
        report.removed.append(f"{link} is removed. {did}, and the unit that it leads to is not "
                              "there any more.")


def _or_with(role: str, pid: int | None, plan: Plan) -> str:
    """The end of the sentence that says how a role is ended in its terminal, with the line that
    ends it from another one, where the number of its process is known.

    None is given that has been tried in vain: except on Windows, `_stop` sends the recorder that
    its status file names the signal that `kill` sends, and the icon as well. A recorder is not to
    be killed outright: on a Mac what writes its files goes on then, and nothing ends it."""
    try:
        tried = autostart._system() != "win32" and (
            role == "icon" and icon.pid(plan.dirs) == pid
            or role == "client" and _is_findable(plan.dirs, plan.ring)
            and client_cli._recorder_pid(plan.dirs) == pid)
    except OSError:
        tried = False
    return "." if tried else _or_by_number(pid)


def _or_by_number(pid: int | None) -> str:
    if not pid:
        return "."
    ends = f"taskkill /T /F /PID {pid}" if autostart._system() == "win32" else f"kill {pid}"
    return f", or with `{ends}`."


def _started_since(plan: Plan, still: set[str], gone: bool, report: Report) -> None:
    """Say of each role of this home that it runs, where the last look had found none: somebody has
    started it since. It is not ended, because whoever did so is at work with it. `still` are the
    roles of which something was left before, and `gone` is whether the files are. Of one that had
    not ended that is told already."""
    ended = {role for role in _roles()
             if f"The {_NOUN[role]} has ended" in "\n".join(report.removed)}
    for role in _roles():
        runs, pid = (False, None) if role in still - ended else _running(role, plan)
        if runs:
            again = _go_on(plan.typed)
            without, then = ("", _until(role, again)) if not gone else (
                "It works without the files that are named above as removed, and what it writes "
                "now stays. ", f"{again} then removes what is left.")
            report.left.append(
                f"The {_NOUN[role]} runs: it was started after this command had looked for one. "
                f"{without}End it with Ctrl-C in the terminal that it runs in"
                f"{_or_by_number(pid)} {then}")


def _answered_for(role: str, plan: Plan) -> object:
    """The number that a role of this home wrote down, where the role answers for it: the server at
    its address, and the recorder and the icon by when their process started. Windows does not tell
    that, and there each of the two answers with the lock that it holds."""
    try:
        if role == "server":
            return (running.find(plan.dirs) or {}).get("pid")
        if role == "icon":
            return icon.pid(plan.dirs)
        if not _is_findable(plan.dirs, plan.ring):
            return None
        if autostart._starts_are_told():
            return client_cli._recorder_pid(plan.dirs)
        if client_cli._held(plan.dirs):
            return autostart._wrote(pairing.recorder_dir(plan.dirs) / "status.json").get("pid")
    except OSError:
        pass
    return None


def _running(role: str, plan: Plan) -> tuple[bool | None, int | None]:
    """Whether the role of this home runs now, None where that cannot be told, and the number of
    its process for a line that ends it.

    A process whose home the system does not tell is known by the number that the role wrote down,
    which can be another program's by now. So it is named only where the role answers for it."""
    listed = _processes()
    pids = plan.pids | _own_pids(plan.dirs, plan.ring, listed)
    ours = [one for one in listed or [] if one.role == role and _is_ours(one, plan.dirs, pids)]
    number = next((one.pid for one in ours if one.dirs is not None), None)
    if ours and number is None and _answered_for(role, plan) in [one.pid for one in ours]:
        number = ours[0].pid
    return _runs(role, plan.dirs, plan.ring, pids, listed), number


def _stop(role: str, dirs: paths.Dirs, ring_: Ring) -> list[str]:
    """End a role that runs without its entry, as `jobos client stop` and `jobos server stop` do.
    Returns what kept it from ending, if something did."""
    try:
        if role == "server":
            if running.stop(dirs) is False:
                return [f"the server did not end within {running.STOP_SECONDS} seconds"]
            return []
        if role == "icon":
            return [] if icon.stop(dirs) else [
                f"the icon did not end within {icon.STOP_SECONDS} seconds"]
        if not _is_findable(dirs, ring_):
            return ["it is found by its ring, for which its settings give no whole path"]
        said = io.StringIO()
        with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(said):
            client_cli._stop(argparse.Namespace())
        refused = said.getvalue().strip().removeprefix("jobos: ")
        return [refused] if refused else []
    except (running.Refused, OSError) as error:
        return [_why(error)]


# What lies outside the three directories

def _shared_with(plan: Plan, report: Report) -> str:
    """For whom what all homes share has to stay (`_sharing`). This is asked again before each
    removal of such a thing: another home can have been set up, or started, meanwhile."""
    listed = _processes()
    report.others = _sharing(plan.dirs, plan.pids | _own_pids(plan.dirs, plan.ring, listed),
                             listed)
    return report.others


def _end_reader(plan: Plan, report: Report) -> None:
    """End the reader's sessions in the person's Chrome: the tab, with the group that it stands in,
    and the process that `chrome-use` runs for JobOS. Nothing of `chrome-use` itself goes.

    A recorder ends the session itself when it ends, so what is found here is that of one that was
    killed or that could not reach the browser. While a recorder runs, the session is its own. A
    reader that is off has ended its session when it was switched off, so a failure to end it once
    more says nothing.

    Where the session of a reader that is on could not be ended, its directory stays, by which it
    is found again, and the file of the switch, by which the next run knows that there is something
    to end (`_left_open`). The switch in it is off: whoever pairs this computer anew has switched no
    reader on. The file goes once the session is ended, also where everything else has to stay.
    """
    start = program("chrome-use")
    if not plan.sessions or start is None or _running("client", plan)[0] is not False:
        return
    shared_with = _shared_with(plan, report)
    if shared_with:
        if plan.reads:
            report.kept.append(f"The reader's tab in Chrome stays for {shared_with}.")
        return
    switch = reader_run.switch_file(plan.dirs)
    for session in plan.sessions:
        chrome = browser.ChromeUse(session.removeprefix("jobos-"), start[0], dirs=plan.dirs)
        try:
            with reader_run.lease(chrome.directory, seconds=0):
                chrome.end()
        except browser.BrowserError as error:
            if plan.reads:
                report.left.append(
                    "The reader's tab in Chrome, and what `chrome-use` runs for it: "
                    f"{_sentence(error.message)} With Chrome open, "
                    f"`{_end_by_hand(start[0], chrome.session)}` ends both, and so does "
                    f"{_go_on(plan.typed)}, for which {chrome.directory} and {switch} stay.")
                report.needed += [chrome.directory, switch]
                if not plan.stuck:      # else the pairing is there, and the switch as it was
                    files.write_json(switch, {"on": False, "left_open": True}, private=True)
        else:
            if plan.reads:
                report.removed.append("The reader's tab in Chrome is closed, and what `chrome-use` "
                                      "ran for it has ended.")
    if switch not in report.needed and not plan.stuck and _left_open(plan.dirs):
        files.remove(switch)


def _end_by_hand(chrome_use: str, session: str) -> str:
    """The line that ends a session of `chrome-use`, which reads its name from the environment."""
    if autostart._system() == "win32":
        [named] = about.powershell_lines({"AGENT_BROWSER_SESSION": session})
        return f"{named}; & {about.for_powershell(chrome_use)} close"
    return f"AGENT_BROWSER_SESSION={_quoted(session)} {_quoted(chrome_use)} close"


def _name_key() -> str:
    """The key of the registry that has Windows sign the notifications of this home's icon as
    JobOS's. Empty where there is none."""
    if autostart._system() != "win32":
        return ""
    winreg, key = autostart._winreg(), icon_windows.name_key()
    try:
        with winreg.OpenKey(winreg.HKEY_CURRENT_USER, key):
            pass
    except FileNotFoundError:
        return ""
    except OSError:
        pass        # It is there, and its removal says what is wrong with it.
    return f"HKCU\\{key}"


def _about_name() -> list[Thing]:
    key = _name_key()
    return [Thing(f"the registry key {key}, which has Windows sign the icon's notifications as "
                  "JobOS's", name=f"the registry key {key}")] if key else []


def _remove_name(report: Report) -> None:
    """Remove what `_about_name` names. An icon that was started in a terminal has no entry and
    leaves this key all the same."""
    key = _name_key()
    if not key:
        return
    try:
        icon_windows.forget_name()
    except OSError as error:
        report.left.append(f"The registry key {key} stays: {_why(error)}. `reg delete {key} /f` "
                           "removes it.")
    else:
        report.removed.append(f"The registry key {key} is removed, which had Windows sign the "
                              "icon's notifications as JobOS's.")


def _remove_application(plan: Plan, report: Report, still: set[str]) -> None:
    """Remove the helper application of a Mac, after macOS has forgotten what it allowed it. macOS
    looks the application up for that, so where it does not forget, the application stays. Where
    another application has the identifier of JobOS's, macOS is not asked to forget: it would take
    the permissions of that one too."""
    application, (builds, stays) = _application(), _builds()
    report.kept += stays
    if application is None and not builds:
        return
    what = [*([str(application)] if application else []),
            *([f"what was left of a build of the application in {builds[0].parent}"] if builds
              else [])]
    if users := [f"the {_NOUN[role]}" for role in ("client", "icon") if role in still]:
        report.kept.append(f"{_capital(_and(what))} {'stay' if len(what) > 1 else 'stays'} with "
                           f"{_and(users)}.")
        return
    shared_with = _shared_with(plan, report)
    if shared_with:
        report.kept.append(f"{application or 'What was left of a build of the application'} stays "
                           f"for {shared_with}{', with what macOS allows it' * bool(application)}.")
        return
    kept = _allowed_still(plan.settings)
    if application is not None and not kept:
        # macOS knows the identifier of an application only once it has opened the application.
        macos.allowed(str(application / macos.PROGRAM))
        refused = _refusals(*_forget())
        if refused:
            report.left.append(
                _sentence(f"{application} stays, because macOS did not forget what it allowed it: "
                          f"{refused}")
                + " In System Settings, under Privacy & Security, select JobOS in the lists of "
                  "Screen & System Audio Recording, of Microphone and of "
                f"{private_mac.permission().name} and press the minus sign, and turn its switches "
                "under Automation off. "
                f"Then `{_by_hand(application, whole=True)}` removes it.")
            application = None
    if application is not None:
        notes = "" if kept else _refusals(FORGET_NOTES)
        # Preferences that were never written are no failure.
        failed = bool(notes) and not _NO_NOTES.search(notes)
        if failed:
            report.left.append(f"The application's preferences: {notes}. "
                               f"`{' '.join(FORGET_NOTES)}` removes them.")
        if _remove_whole(application, report):
            report.removed.append(f"{application} is removed" + (
                "." if kept else ", and macOS was told to forget what it allowed it."))
            report.kept += kept
        if not (kept or failed):
            _remove_preferences(report, _go_on(plan.typed))
    if [path for path in builds if _remove_whole(path, report)]:
        report.removed.append("What was left of a build of the application is removed from "
                              f"{builds[0].parent}.")


def _remove_extension(plan: Plan, report: Report, still: set[str]) -> None:
    """Remove the extension of GNOME and its entry in GNOME's settings, and nothing else there."""
    place = _extension()
    if place is None:
        return
    if stays := _stays(plan, report, still):
        report.kept.append(f"{_capital(EXTENSION)} stays {stays}.")
        return
    try:
        gnome_extension.remove()
    except OSError as error:
        report.left.append(_sentence(f"{_capital(EXTENSION)} is not removed: {_why(error)}")
                           + f" `{_by_hand(place, whole=True)}` removes it.")
    else:
        report.removed.append(f"{_capital(EXTENSION)} is removed, and its entry in GNOME's "
                              "settings.")


def _put_rule_back(plan: Plan, report: Report, still: set[str]) -> None:
    """Switch the rule of KDE Plasma on again where JobOS has switched it off."""
    if not plasma.switched_off(plan.dirs):
        return
    if stays := _stays(plan, report, still):
        report.kept.append(f"{_capital(RULE)} stays off {stays}.")
        return
    try:
        plasma.put_back(plan.dirs)
    except OSError as error:
        report.left.append(_sentence(f"{_capital(RULE)} is still off: {_why(error)}")
                           + " In the System Settings it stands under Notifications, as \"During "
                             "screen sharing\".")
    else:
        report.removed.append(f"{_capital(RULE)} is on again.")


def _stays(plan: Plan, report: Report, still: set[str]) -> str:
    """For what a change to the desktop stays that JobOS has made: for a recorder that goes on, or
    for another JobOS of this account. Empty where it goes."""
    if "client" in still:
        return "with the recorder"
    shared_with = _shared_with(plan, report)
    return f"for {shared_with}" if shared_with else ""


def _remove_preferences(report: Report, again: str) -> None:
    """Remove the file of the application's preferences once nothing is in it. macOS empties the
    file when it deletes them, which can be a moment later, and leaves it. `again` is the line that
    goes on (`_go_on`)."""
    held = Path.home() / "Library" / "Preferences" / f"{IDENTIFIER}.plist"
    until = time.monotonic() + GONE_SECONDS
    while own_files.of_this_account(held, stat.S_ISREG):
        if _is_empty_plist(held):
            return _remove_named([held], "The application's preferences", report, again)
        if time.monotonic() >= until:
            report.kept.append(f"{held} stays, because macOS has not emptied it. "
                               f"`{_by_hand(held)}` removes the application's preferences.")
            return
        time.sleep(0.25)


def _is_empty_plist(path: Path) -> bool:
    try:
        return plistlib.loads(path.read_bytes()) == {}
    except Exception:       # no such list, for which the module has errors of several kinds
        return False


def _refusals(*commands: tuple[str, ...]) -> str:
    """Run these commands, and return what those said that failed. Empty where none did."""
    said = []
    for words in commands:
        try:
            _do(*words)
        except Refused as refused:
            said.append(str(refused).rstrip("."))
    return "; ".join(said)


def _leave_agents(plan: Plan, report: Report, terminal: Terminal) -> None:
    """Take the plugin of this home out of each Hermes agent (`hermes.remove`). One in which
    something is left stays on JobOS's list, from which the next removal goes on: once the plugin
    or its settings are gone, nothing else tells that the agent had it. So an agent that is not on
    the list is written onto it first."""
    listed = hermes.agents_file(plan.dirs)
    stays = (_not_taken_out(plan.dirs, plan.agents, _shared_with(plan, report),
                            _go_on(plan.typed)) if plan.agents
             else "")
    if stays:
        report.left.append(stays)
        report.needed.append(listed)
        report.kept += [said for agent in plan.agents for said in _pictures_stay(agent)]
        return
    was_there = os.path.lexists(listed)
    missing = [one for one in listed.parents if not os.path.lexists(one)]
    for agent in plan.agents:
        known = hermes.known_agents(plan.dirs)
        if agent not in known and not _why_no_list(plan.dirs, known):
            try:
                files.write_json(listed, [*known, agent])
            except OSError as error:
                report.left.append(
                    f"The plugin stays in the Hermes agent at {agent['home']}, because the agent "
                    f"could not be written onto JobOS's list first: {_why(error)}. Once that is "
                    f"put right, {_go_on(plan.typed)} goes on with it.")
                report.kept += _pictures_stay(agent)
                continue
        another, _ = _whose_plugin(plan.dirs, agent)
        if not (another or hermes.shut(agent)) and os.path.isdir(agent["home"]):
            terminal.say(f"Taking the plugin out of the Hermes agent at {agent['home']}.")
        behind = hermes.pictures_behind_a_link(agent)
        done, left = hermes.remove(plan.dirs, agent)
        (report.kept if another else report.removed).extend(
            said for said in done if said not in behind)
        report.kept += (_pictures_stay(agent) if another or left and _has_plugin(agent) is not False
                        else behind)
        if left:
            report.needed.append(listed)
            named = ["--profile", agent["profile"]] if agent["profile"] else []
            report.left.append(
                f"{' '.join(map(_sentence, left))} Once that is put right, "
                f"{_go_on(plan.typed)} or "
                f"`{_jobos('hermes', 'remove', *named)}` goes on with it.")
    if _why_no_list(plan.dirs, hermes.known_agents(plan.dirs)):
        report.needed.append(listed)
    if not was_there and listed not in report.needed:
        files.remove(listed)        # it was this command that made it, and a directory for it
        _drop_empty(*missing)


def _take_entries_out(plan: Plan, report: Report, terminal: Terminal) -> None:
    """Take the entries of `jobos connect` out of the AI agents, as they stand by now. JobOS's list
    of them goes with the files, unless a further run needs it, or another JobOS with this home for
    an entry that it made."""
    now = _entered(plan.dirs)
    left = [*now.left]
    for entry in now.goes:
        terminal.say(f"Taking the entry `{entry.name}` out of {connect.AGENTS[entry.agent].name}.")
        done, kept, undone = connect.take_out(plan.dirs, entry)
        report.removed += done
        report.kept += kept
        if not done:    # else it is about the list, and what becomes of that is said with the files
            left += undone
    report.kept += now.kept
    report.left += left
    if left or now.theirs:
        report.needed.append(connect.entries_file(plan.dirs))


def _has_plugin(agent: dict) -> bool | None:
    """Whether the plugin is in this agent, None where this account cannot look for it."""
    return None if hermes.shut(agent) else os.path.isfile(hermes.plugin_in(agent))


# Files

DATA = (Class.RECORDINGS, Class.RECORDS, Class.SETTINGS)
"""What goes with a yes to the second question alone."""


def _remove_files(plan: Plan, delete: bool, report: Report) -> bool:
    """Remove the files of this home, of which no role runs any more: the logs, the working files
    and the pairing, and with `delete` the recordings, the records and the settings. Each goes by
    its entry on the list, and a directory that JobOS has made goes when nothing is in it any more.
    What is kept is named with where it is. What a step that failed has to find again
    (`Report.needed`) stays too. Returns whether something stays that came after the plan was shown.

    Where the recorder keeps its recordings is read from its settings, so they go last. On the list
    of the deletions is what no later JobOS may deliver, so it goes after every recording. The notes
    of which recordings a server has go after those of the ring, and stay where one of them does.
    """
    dirs, goes = plan.dirs, (Class.WORKING, Class.PAIRING, *(DATA if delete else ()))
    again = _go_on(plan.typed)
    unfinished = {} if delete else _finish_deletions(plan, report)
    # As the state directory tells, and the server itself of the last ones.
    undelivered = _undelivered(dirs, plan.ring, *(
        [one for one in some if one.name not in report.taken]
        for some in _unsent(dirs, plan.ring, plan.since)))
    listed = hermes.agents_file(dirs)
    if delete and listed in report.needed and os.path.lexists(listed):
        why = _why_no_list(dirs, hermes.known_agents(dirs))
        report.kept.append(f"JobOS's list of agents stays in {listed}, " + (
            f"because it cannot be used ({why}) and can name an agent that has the plugin. Once it "
            f"is put right or deleted, {again} goes on." if why
            else "for the agents in which something is left."))
    entered = connect.entries_file(dirs)
    if entered in report.needed:
        report.kept.append(f"JobOS's list of its entries in AI agents stays in {entered}, for "
                           "those that are still there.")

    def is_needed(path: str) -> bool:
        return any(Path(path).is_relative_to(one) for one in report.needed)

    keeps = not delete and _keeps_notes(dirs, plan.ring)
    found = _walk_again(plan)
    notes = _notes_that_stay(dirs, found, plan.ring) if keeps or delete else None
    lasting = _list_that_stays(dirs, found, plan.ring)
    covered = _covered(dirs, found, plan.ring) if lasting and delete else None
    going, gone = _that_go(plan, found, goes)
    going = [one for one in _without(going, None if delete else notes) if not is_needed(one.path)]
    last = {one.path for one in going if _is_the_list(dirs, one)
            or delete and notes and one in notes.files}
    refused, settings = {}, dirs.config / "recorder.json"
    _delete_the_keychain(dirs, found, going)
    for one in going:
        if one.path == str(settings) and (
                there := _ring(dirs, plan.settings, found)).outside:
            report.needed.append(settings)
            report.kept.append(f"The recorder's settings stay in {settings}, because {again} finds "
                               f"{there.place} by them.")
        elif one.path not in last and (why := _take(one)):
            refused[one.path] = why
    if covered is not None and not any(map(os.path.lexists, covered)):
        lasting = None
    if delete and not (plan.ring.place and ring.list_segments(plan.ring.place)):
        notes = None
    going = _without(going, lasting, notes)
    refused.update((one.path, why) for one in going if one.path in last and (why := _take(one)))
    directories = [one for one in (*plan.found, *found) if one.kind is Kind.DIRECTORY]
    report.removed += [said for group in _groups(dirs, [*directories, *gone, *going], plan.ring)
                       if (said := _went(group, {*refused, *map(str, report.needed)}))]
    report.left += _why_they_stay({**unfinished, **refused}, again)
    _remove_named(_sockets(), "The recorder's working files", report, again)
    _remove_temporary(plan, report)
    if delete:
        for one in undelivered:
            went = [path for path in one.sizes if not os.path.lexists(path)]
            if went:
                thing = one.thing(went)
                report.removed.append(f"Deleted with them: {thing.what}, "
                                      f"{describe.size(thing.size)}.")
        if not os.path.lexists(server_run.store_path(dirs)):
            report.own_server.clear()
    report.kept += _drop_directories(dirs, found)
    now = _walk_again(plan)
    there = _ring(dirs, plan.settings, now)
    came = [one.path for one in _without(
        [*_files(now, *goes), *(there.outside if delete else ())], lasting, notes)
            if one.path not in refused and not is_needed(one.path)]
    report.left += _came_since(came, _go_on(_as_typed(plan).typed))
    for thing, group in _kept(dirs, now, there, undelivered, notes, lasting):
        # With `delete` what is left was refused or came since, but for what a pass keeps, the list
        # of the deletions and the notes.
        if delete and group and group is notes:
            report.kept.append(f"{_capital(str(thing))}. {again} counts by them, and removes them "
                               "with the recordings.")
        elif not delete or thing.path == _passes(dirs) or lasting and group is lasting:
            report.kept.append(f"{_capital(str(thing))}.{_how_to_find(dirs, now, group)}")
    if plan.unused and (lasting or _out_of_reach(deletions.deletions_file(dirs))):
        report.kept.append(_not_used(dirs, plan.unused))
    report.kept += [*_ring_stays(plan.ring, delete), *_moved_files(plan.settings, dirs)]
    for one in now:
        if one.error:
            (report.left if one.what in goes else report.kept).extend(_unread([one]))
    report.foreign += [f"{said}." for said in (*_beside_the_three(dirs), *_others(now))]
    report.foreign += _links_there(dirs, now)
    return bool(came)


def _walk_again(plan: Plan) -> list[Entry]:
    """What is in the three directories now. What the plan has left to the person stays theirs: a
    directory that another program fills would count as JobOS's again once the recording or the
    link that was in it is gone."""
    others = {one.path for one in plan.found if one.what is Class.UNKNOWN}
    return [replace(one, what=Class.UNKNOWN)
            if one.what is Class.WORKING and one.path in others else one
            for one in own_files.walk(plan.dirs, _other_applications(plan.settings))]


def _that_go(plan: Plan, now: Iterable[Entry],
             goes: tuple[Class, ...]) -> tuple[list[Entry], list[Entry]]:
    """The files of the classes `goes`, in the order of the classes: those that are there `now`,
    and those that have gone since the plan was made, by a step of this command or by themselves.

    These are the files that the plan was made from, and with them what came until every role had
    ended, under JobOS's own names and of a kind that the plan had named: the recorder closes the
    recording that it had begun, a server on this computer takes what is delivered to it, and the
    steps of this command write their notes. What comes later stays. So does what came of a kind
    that the plan had not named, and into a ring outside JobOS's directories, of which the question
    said how many recordings there are.

    What an earlier pairing has left in the ring is set aside by a pass, the last one as well. It
    goes from there too, and is counted there alone."""
    there, asked = {one.path for one in now}, {one.path for one in plan.found}
    named = {Class.WORKING, *(one.what for one in _files(plan.found, *goes))}
    had = {os.path.basename(one.path) for one in (*plan.found, *plan.ring.outside)}
    moved = {one.path: os.path.basename(one.path) for one in _files(now, Class.RECORDINGS)
             if one.path not in asked and os.path.basename(one.path) in had
             and Path(one.path).is_relative_to(client_run.set_aside_dir(plan.dirs))}
    going = [one for one in _files(now, *goes)
             if one.path in asked or one.what in named or one.path in moved]
    # That the pairing went is said where it was ended.
    gone = [one for one in _files(plan.found, *goes)
            if one.path not in there and one.what is not Class.PAIRING]
    if Class.RECORDINGS in goes:
        for one in plan.ring.outside:
            (going if os.path.lexists(one.path) else gone).append(one)
    gone = [one for one in gone if os.path.basename(one.path) not in moved.values()]
    return sorted(going, key=lambda one: goes.index(one.what)), gone


def _take(one: Entry) -> OSError | str:
    """Remove a file of the list. Returns why it stays, the error of the system or a sentence, and
    nothing where it is gone.

    It is looked at once more, because other programs run on: it has to be what it was, and no link
    may be on the way down to it."""
    try:
        now = os.lstat(one.path).st_mode
        other = stat.S_ISDIR(now) or stat.S_ISREG(now) != (one.kind is Kind.FILE)
        if other or _at_a_link(one):
            return f"{one.path} is no longer what the plan was made from, and stays."
        files.remove(one.path)
    except FileNotFoundError:
        pass
    except OSError as error:
        return error
    return ""


def _at_a_link(one: Entry) -> bool:
    """Whether a link is in the place of the entry now, or on the way down to it from the directory
    that it was found in, one of the three or a ring."""
    path = Path(one.path)
    return any(own_files.is_link(at) for at in (path, *path.parents) if at.is_relative_to(one.top))


def _groups(dirs: paths.Dirs, found: Iterable[Entry], ring_: Ring) -> list[Group]:
    """These files as the summary names them, in the order in which they go."""
    asked = {one.path for one in ring_.outside}
    outside = tuple(one for one in found if one.path in asked)
    found = [one for one in found if one.path not in asked]
    working = [replace(group, what=f"the {group.what}") if group.what == LOGS else group
               for group in _working(found)]
    return [*working, *_grouped(_files(found, Class.PAIRING), lambda one: (
        "the files of a pairing", one.top)),
        *_recorded(dirs, found, replace(ring_, outside=outside)), *_settings(found)]


def _went(group: Group, stay: Iterable[str]) -> str:
    """The sentence about the files of a group that are gone. Those that `stay` have their own.
    Empty where none is gone."""
    gone = [one for one in group.files if one.path not in stay]
    if not gone:
        return ""
    size, all_of_them = describe.size(sum(one.size for one in gone)), len(group.files)
    if len(gone) < all_of_them:
        return (f"{_capital(group.what)}: {len(gone)} of {all_of_them} are removed from "
                f"{group.path}, {size}.")
    is_one = group.what in (WINDOWS, FFMPEG)
    return (f"{_capital(group.what)} {'is' if is_one else 'are'} removed from "
            f"{group.path}, {size} in {len(gone)} file{'' if len(gone) == 1 else 's'}.")


def _went_with_the_pairing(plan: Plan, delete: bool) -> list[str]:
    """What there is to say of the files that have gone although all others stay: leaving a server
    takes what was noted of it, and with `delete` the recordings that it has."""
    goes = (Class.WORKING, *([Class.RECORDINGS] if delete else []))
    asked = [*_files(plan.found, *goes), *(plan.ring.outside if delete else ())]
    there = {one.path: "" for one in asked if os.path.lexists(one.path)}
    directories = [one for one in plan.found if one.kind is Kind.DIRECTORY]
    return [said for group in _groups(plan.dirs, [*directories, *asked], plan.ring)
            if (said := _went(group, there))]


def _came_since(there: Iterable[str], again: str) -> list[str]:
    """What there is to say of files that came after the plan was shown, by their directories, with
    the line that goes on (`_go_on`)."""
    names: dict[str, list[str]] = {}
    for path in there:
        above, name = os.path.split(path)
        names.setdefault(above, []).append(name)
    return [f"{_named(those)} in {above} came after the plan was shown, and "
            f"{'stays' if len(those) == 1 else 'stay'}. {again} goes on with "
            f"{'it' if len(those) == 1 else 'them'}." for above, those in names.items()]


def _drop_directories(dirs: paths.Dirs, found: list[Entry]) -> list[str]:
    """Remove the directories on the list that JobOS has made and in which nothing is any more, the
    deepest first. The home of the account can be one of them, and stays. Returns what there is to
    say of those that are empty and that the system keeps."""
    home, said = Path.home(), []
    # By their real places, because one of the three can lie in another.
    for one in sorted(found, key=lambda one: len(Path(os.path.realpath(one.path)).parts),
                      reverse=True):
        if one.own and not _at_a_link(one) and not _inside(home, Path(one.path)):
            try:
                files.patiently(os.rmdir, one.path)
            except FileNotFoundError:
                pass
            except OSError as error:
                with contextlib.suppress(OSError):
                    if not os.listdir(one.path):
                        said.append(_sentence(f"{one.path} stays, with nothing in it: "
                                              f"{error.strerror or error}"))
    _drop_empty(*filter(None, [_made_around(dirs)]))
    return said


def _links_there(dirs: paths.Dirs, now: Iterable[Entry]) -> list[str]:
    """The links that are in JobOS's directories at the end, and those in the place of one, with
    why what is behind such a one is there."""
    links = [one for one in now if one.what is Class.LINK]
    said = [f"{one.path}, a link to {one.leads_to}."
            + (f" {NOT_FOLLOWED}" if one.path == one.top and _behind(dirs, one) == NOT_FOLLOWED
               else "") for one in links[:NAMED]]
    more = len(links) - NAMED
    return [*said, *([f"{more} more links in JobOS's directories."] if more > 0 else [])]


def _recordings_by_hand(ring_: Path) -> str:
    """The command that removes the recordings of a directory into which nobody can look now. It
    goes by their names, because that can be a whole disk with other things of the person's."""
    if autostart._system() == "win32":
        place = about.for_powershell(ring_)
        return (f"Get-ChildItem -LiteralPath {place} | Where-Object Name -Match "
                r"'^[av]-20\d{6}T\d{6}\.mkv$' | Remove-Item -Force")
    return f"rm {_quoted(str(ring_))}/[av]-20??????T??????.mkv"


def _how_to_find(dirs: paths.Dirs, now: Iterable[Entry], group: Group | None) -> str:
    """What follows on the sentence about files that are kept: the line that deletes them, or by
    which names they are known where no line deletes them and nothing else. The records, the
    settings and the list of deletions are few and are named each. The recordings are named by the
    forms of their names."""
    if group is None:
        return ""
    line = _by_hand(group.path, whole=True) if _is_all_of(dirs, now, group) else ""
    if line:
        return f" `{line}` deletes that."
    names = [f"`{os.path.basename(one.path)}`" for one in group.files
             if one.what in (Class.RECORDS, Class.SETTINGS, Class.WORKING)]
    like = [f"`{example}`" for example in EXAMPLES if any(
        one.what is Class.RECORDINGS and one.path.endswith(Path(example).suffix)
        for one in group.files)]
    known = [*([_named(names)] if names else []),
             *([f"the files with names like {_and(like)}"] if like else [])]
    return f" {'It is' if known == names[:1] else 'They are'} {_and(known)}." if known else ""


EXAMPLES = ("v-20260314T101500.mkv", "v-20260314T101500.mkv.0123456789abcdef.part",
            "20260314T1015-0123.json", "20260314T1015-0123.txt",
            "20260314T1015-0123.txt.ab12cd34.tmp", "3-1.mp4", "w-20260314T101500.jsonl")
"""A name of each form in which recordings and what was made of them are kept: a recording, one that
has not arrived yet, the two files of a transcript, one that was not written to its end, a file that
was built of a stretch, and one of the log of the windows."""


def _is_all_of(dirs: paths.Dirs, now: Iterable[Entry], group: Group) -> bool:
    """Whether the directory of a group holds the files of the group and nothing else, so that it
    can be deleted as a whole: no link, nothing that is not known, no directory that JobOS has not
    made, and none in which other programs keep their files too: not the account's home, not the
    directory for the settings of every program, and no place of another one of the three, whether
    that is there or not. What lies among the files of the passes is not deleted as a whole either,
    nor is a directory outside the three."""
    here, three = group.path, _three(dirs)
    if (not any(_inside(here, one) for one in three)
            or any(_inside(one, here) for one in (Path.home(), autostart._config_home()))
            or sum(_inside(one, here) for one in three) > (here in three)
            or here != _passes(dirs) and _inside(here, _passes(dirs))):
        return False
    mine, whose = {one.path for one in group.files}, {one.what for one in group.files}
    return all(one.path in mine or one.kind is Kind.DIRECTORY and not one.error
               and (one.own or one.what in whose)
               for one in now if Path(one.path).is_relative_to(here))


def _finish_deletions(plan: Plan, report: Report) -> dict[str, OSError]:
    """Remove what is still here of the stretches that the person has had deleted. The recorder,
    which would do that, has ended. Where the recordings are not known, or something keeps this
    command from the list, no deletion goes on, and that is said of each of which something is
    here or can be. Returns the recordings that the system refused to remove, with its error."""
    dirs, why, refused = plan.dirs, plan.ring.why or plan.blocked, {}
    noted, _ = _deletions(dirs)
    if not plan.ring.place and not plan.ring.behind:
        why = "where the recorder keeps its recordings is not known"
    if why:
        report.kept += [
            "What is still here of "
            + (f"the recordings {_whose(one, 'had had')}," if one.names is None
               else f"{_recordings(len(one.names))} {_whose(one, 'had had')}")
            + f" stays, because {why}."
            for one in _of_what_is_here(dirs, noted, plan.ring, said=True)]
        return {}
    for one, held in _unfinished(dirs, noted):
        log = [each.path for each in deletions.windows(dirs, one, held)]
        try:
            done = deletions.clear(dirs, one, closed=True)
            gone, failed = done.removed, done.failed
        except OSError as error:
            # As on a full disk, where nothing can be noted. The recordings go before that, and the
            # notes about them with the other files.
            failed = [(each, error) for each in held if os.path.lexists(each.path)]
            gone = [each for each in held if not os.path.lexists(each.path)]
        if gone:
            report.removed.append(f"{_recordings(len(gone))} {_whose(one, 'had had')}"
                                  f"{',' if one.names is None else ''} went now.")
        refused.update((str(recording.path), error) for recording, error in failed)
        for path in log:
            try:
                files.remove(path)      # where the deletion could not, this says why
            except OSError as error:
                refused[str(path)] = error
        if any(str(path) not in refused for path in log):
            report.removed.append(f"The log of the windows {_whose(one, 'had had')}"
                                  f"{',' if one.names is None else ''} went now.")
    return refused


def _remove_temporary(plan: Plan, report: Report) -> None:
    """Remove what JobOS has left in the temporary directory, unless another home uses it. Where it
    is the one of an agent, its pictures have gone or stay with the plugin (`_leave_agents`)."""
    here = Path(tempfile.gettempdir())
    played, seen, directories = _made_to_play(), _looked_at(), _screens()
    locks = _locks_of_the_application()
    if any(paths.is_one_place(hermes.temporary_of(agent), here) for agent in plan.agents):
        seen, directories = [], []
    if not (played or locks or seen or directories):
        return
    shared_with = _shared_with(plan, report)
    if shared_with:
        report.kept += [f"{_capital(one.what)} stay in {one.path} for {shared_with}."
                        for one in _about_temporary(plan.agents)]
        return
    again = _go_on(plan.typed)
    _remove_named(played, "The copies of recordings that were made to be played", report, again)
    _remove_named(locks, "The empty files that the application left behind", report, again)
    if directories:
        _remove_pictures(here, report, again)


def _remove_pictures(temporary: Path, report: Report, again: str) -> None:
    """Remove the pictures that agents looked at from this temporary directory, and what is empty
    then of the directories that the plugin has made for them."""
    directories = _screens(temporary)
    _remove_named(_looked_at(temporary), "The pictures that an agent looked at", report, again)
    _drop_empty(*directories)


def _remove_named(found: Iterable[Path], what: str, report: Report, again: str) -> None:
    """Remove these files, each a name of JobOS's own. A link is removed as a link. `again` is the
    line that goes on (`_go_on`)."""
    places: dict[Path, None] = {}
    refused = {}
    for path in dict.fromkeys(found):
        try:
            if files.remove(path):
                places[path.parent] = None
        except OSError as error:
            refused[str(path)] = error
    report.left += _why_they_stay(refused, again)
    if places:
        report.removed.append(f"{what} are removed from {_and(map(str, places))}.")


def _why_they_stay(refused: dict[str, OSError | str], again: str) -> list[str]:
    """Why files are still there that this command was to remove, by their paths, as sentences, the
    first `NAMED` of them. What the system refuses because of a directory is said once for that.
    No command of the shell is given there, because it would be refused as well: `again` goes on
    with the files once that is put right (`_go_on`)."""
    said: dict[tuple[str, str], list[str]] = {}
    for path, why in refused.items():
        if not isinstance(why, OSError):
            of = (path, why)
        elif _is_of_the_directory(why):
            of = (os.path.dirname(path), "")
        else:
            of = (path, _refused(Path(path), why))
        said.setdefault(of, []).append(path)
    sentences, more = [], 0
    for number, ((at, sentence), those) in enumerate(said.items()):
        if number >= NAMED:
            more += len(those)
        elif sentence:
            sentences.append(sentence)
        else:
            why, one = refused[those[0]], len(those) == 1
            sentences.append(
                (f"{those[0]} stays, because the system does not let it be removed from its " if one
                 else f"{len(those)} files in {at} stay, because the system does not let them be "
                      "removed from that ")
                + f"directory: {_reason(why)}. Once that is put right, {again} goes on with "
                + ("it." if one else "them."))
    if more:
        sentences.append(f"{more} more files were refused as well. {again} names them once these "
                         "are put right.")
    return sentences


def _is_of_the_directory(error: OSError) -> bool:
    """Whether a file was not removed because of the directory that it is in, or of its disk: these
    take no change. On Windows the reason lies in the file, which another program can have open."""
    return (error.errno in (errno.EACCES, errno.EPERM, errno.EROFS)
            and getattr(error, "winerror", None) is None)


def _once(error: OSError) -> str:
    """What has to be put right before a step goes on that ended with this error."""
    there = os.path.dirname(error.filename) if isinstance(error.filename, str) else ""
    return (f"Once files can be made in {there}"
            if there and _is_of_the_directory(error) and not os.access(there, os.W_OK | os.X_OK)
            else "Once that is put right")


def _reason(error: OSError) -> str:
    return (error.strerror or str(error)).rstrip(".")


def _refused(path: Path, error: OSError) -> str:
    """The file is named as it is there, and not by what it was to be (`paths.refused`)."""
    return f"{path} cannot be used: {_reason(error)}. `{_by_hand(path)}` removes it."


def _drop_empty(*directories: Path) -> None:
    """Remove those of these directories that are empty. The system removes no other, but Windows
    removes a link to a directory in the same way, whatever is in the directory. So links stay."""
    for directory in directories:
        with contextlib.suppress(OSError):
            if not own_files.is_link(directory):
                os.rmdir(directory)


def _remove_whole(path: Path, report: Report) -> bool:
    """Remove a directory with all that is in it. Returns whether nothing of it is left. What the
    system refuses to remove is noted, and the rest goes. A link in it is removed as a link."""
    refused: list[tuple[str, OSError]] = []

    def again(function, name, raised) -> None:
        """Windows refuses for a moment to remove a file that another program looks at. Before
        3.12 Python hands over the error with its type and its traceback."""
        error = raised if isinstance(raised, BaseException) else raised[1]
        if function in (os.unlink, os.rmdir):
            try:
                files.patiently(function, name)
                return
            except OSError as last:
                error = last
        # What is gone meanwhile was not refused, and that a directory is not empty in which
        # something was refused says nothing new.
        if not (isinstance(error, FileNotFoundError)
                or refused and error.errno in (errno.ENOTEMPTY, errno.EEXIST)):
            refused.append((str(name), error))

    if sys.version_info >= (3, 12):
        shutil.rmtree(path, onexc=again)
    else:
        shutil.rmtree(path, onerror=again)
    if refused:
        name, error = refused[0]
        more = f", and {len(refused) - 1} more in it" if len(refused) > 1 else ""
        report.left.append(f"{path} is not wholly removed: {name} was refused with "
                           f"{(error.strerror or str(error)).rstrip('.')}{more}. "
                           f"`{_by_hand(path, whole=True)}` removes it.")
    return not refused


def _own_by_hand(role: str) -> str:
    """`_entry_by_hand` for the entry of this home."""
    way = autostart._way(role)
    if isinstance(way, autostart._RunKey):
        return _entry_by_hand(way.name, None)
    return _entry_by_hand(way.label if isinstance(way, autostart._Launchd) else way.unit, way.path)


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
        quoted = ", ".join(about.for_powershell(str(path)) for path in found)
        return "" if whole else f"Remove-Item -Force -LiteralPath {quoted}"
    ends = "-- " if any(str(path).startswith("-") for path in found) else ""
    return f"rm {'-r ' if whole else ''}{ends}{_quoted(*map(str, found))}"
