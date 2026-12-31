"""`jobos uninstall` on computers in many states, most of which nobody would set up.

Each number in `SEEDS` makes one state (`State`): where the three directories are, what JobOS has
in them, what a person has put beside that, which links there are, what the recorder's settings say
and whether a recorder runs. The command runs in it three times, each time in a fresh copy: with a
no, with a yes and a no, and with two yeses. What it promises is held each time:

1. Nothing but the second yes removes a recording, a record or a setting. A recording that the
   person has had deleted is offered to no server, and where one stays, the list stays that keeps it
   from delivery.
2. What is not JobOS's is never removed and never changed: a file of the person's, a link and what
   it leads to, what a pass keeps, and whatever is outside the three directories but for the
   recordings of a ring there.
3. What the summary calls removed is gone, what it calls kept or left is there, and whatever is
   gone or still there is said.
4. A line that the summary gives for the shell removes what its sentence names, and nothing else.
   One of JobOS is for this home, and one that goes on repeats the options that were typed. It
   does go on, once what the summary names is put right.
5. The plan has named what is not JobOS's before anything is asked, and the second question names
   every kind of thing that its yes deletes.

In every second state `jobos connect` has entered a job into AI agents (`State.of_ai_agents`). What
the five say of those entries stands in one place (`Promises.takes_out`). Where one of them starts
another JobOS, the home is that one's too, and what they say of it is in `Promises.shares`.

A state that breaks one of them prints its seed, the promise and what the state is. One alone:

    python3 -m unittest tests.test_care_uninstall_states.States.test_state_017

A run of the module does not take all of them, because that takes minutes. It takes each state that
once showed a fault, those of the last four kinds, and every fourth of the others (`_in_a_run`).
With `JOBOS_TEST_STATES=all` it takes all, and with `JOBOS_TEST_STATES=2` every second one of the
others. A state that is named, as above, runs in any case, and so do all where `States` is named
alone.

The states that once showed a fault are kept by hand. A run of all of them that finds one adds its
number to `FOUND`, also where the fault was in the test, and the number stays there for good. One
that somebody draws beside these gets the next number here and stands in `SHOWED`, with the number
that makes it. A state that fails only as long as the code for its kind is not written has shown no
fault, because nearly all of its kind do then.

Everything is in a temporary directory, and a line for the shell runs only where every path in it is
below that. A state takes about a sixth of a second.
"""

import contextlib
import errno
import hashlib
import io
import json
import os
import plistlib
import random
import re
import shlex
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest
from collections import Counter
from dataclasses import asdict, replace
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

from jobos import autostart, cli, connect, files, hermes, own_files, paths, ring, uninstall
from jobos.client import api, deletions, front_log, icon, leave_out, pairing, uploader
from jobos.client import run as client_run
from jobos.client.recorder import macos, supervisor
from jobos.own_files import Class, Kind
from jobos.server.store import Store
from tests import connect_support
from tests.care_uninstall_support import RECEIPT, T0, TOKEN, Computer, begins

(FURTHER, UNTOLD, ENTRIES, MACS, TOOLS, PLACED, LINKED, SHUT, OWN, SEEN, ANSWERS, AGAIN, BEGUN,
 WAITS, KEPT, BACK, LONG_AGO, HELD, CUT, NO_CHANGE, ICON) = (
     240, 360, 420, 480, 540, 600, 660, 720, 800, 860, 920, 980, 1020, 1040, 1060, 1100, 1140,
     1180, 1220, 1260, 1300)
"""The states with a higher number have more in them (`State.further`, `State.of_the_roles`,
`State.at_login`, `State.of_a_mac`, `State.of_the_tool`), or are at a place that not every system
gives: with one directory around the three, which JobOS has made and nobody has named, as a Mac and
Windows have it (`PLACED`), and with a link on the way to everything of the account, as there is on
the way to a Mac's temporary directory (`LINKED`). In those above `SHUT` a recorder runs, and the
state directory cannot be used as it could when that one started (`State.shut_off`). In those above
`OWN` the computer is paired with its own server, and something can keep it paired
(`State.own_server`), and in those above `SEEN` agents have looked at pictures of the recorded
screen (`State.looked_at`). In those above `ANSWERS` more waits for the server, and it does not take
everything (`State.of_the_server`). In those above `AGAIN` somebody starts each role again that ran,
while the plugin leaves the agents. In those above `BEGUN` the pairing has begun after some of the
recordings, in those above `WAITS` the recorder is at work in another ring than its settings name
(`State.elsewhere`), and in those above `KEPT` JobOS is installed again afterward and the computer
paired (`Promises.joined`). In those above `BACK` the server has still to do its part of a deletion
that was finished on this computer (`State.brought_back`), and in those above `LONG_AGO` one is on
the list that nobody speaks of any more (`State.refused_long_ago`). In those above `HELD` the
server does not answer, and an entry that the command leaves holds the files, and in those above
`CUT` the person ends the command once the pairing has ended (`State.unfinished`). In those above
`NO_CHANGE` a directory of JobOS's lets nothing go. That is put right afterward, and the person goes
on as the summary says (`Promises.goes_on_later`). Those above `ICON` are each of one of the kinds
before them, on a system on which JobOS has an icon (`State.of_the_icon`)."""

SHOWED = {781: (500250, PLACED + 1), 782: (700213, SHUT + 1), 783: (700658, SHUT + 1),
          784: (700536, LINKED + 1), 785: (293000092, WAITS + 1), 786: (294000168, KEPT + 1),
          787: (294000236, KEPT + 1), 788: (294000269, KEPT + 1), 789: (294000292, KEPT + 1),
          790: (295000181, KEPT + 1), 791: (301000090, BACK + 1), 792: (305000222, CUT + 1),
          793: (304000138, HELD + 1), 794: (304000097, HELD + 1), 795: (305000267, CUT + 1),
          796: (304000009, HELD + 1), 797: (412601068, BEGUN + 1)}
"""States that a longer run has found and that showed a fault, by the number that each has here: the
number that makes it, and one of its kind."""

FOUND = (
    2, 5, 11, 15, 22, 34, 53, 54, 72, 73, 77, 83, 105, 109, 112, 114, 123, 125, 138, 150, 151,
    154, 158, 164, 177, 180, 194, 197, 201, 202, 208, 213, 215, 221, 227, 245, 247, 254, 279,
    310, 331, 350, 354, 362, 371, 384, 392, 397, 399, 405, 419, 427, 429, 430, 433, 449, 450,
    455, 456, 459, 464, 467, 468, 471, 473, 475, 478, 480, 501, 503, 527, 552, 588, 590, 606,
    610, 613, 615, 616, 629, 639, 646, 650, 661, 664, 670, 676, 680, 689, 690, 695, 699, 701,
    713, 724, 732, 743, 754, 762, 765, 771, 778, 820, 914, 986, 1080, 1095, 1111, 1141, 1144,
    1180, 1262, 1271, 1273, 1274, 1276, 1279, 1280, 1282, 1286, 1288, 1293, 1298)
"""The numbers of the other states that once showed a fault, by which each run takes them. The next
one is added here."""

SEEDS = (*range(1, min(SHOWED)), *SHOWED, *range(OWN + 1, ICON + 41))
"""The states. A number that once showed a fault stays here."""


def _in_a_run(says):
    """The states that a run of this module takes, by what `JOBOS_TEST_STATES` says: those that
    showed a fault, the last four kinds, and every fourth of the others. With `all` it is every one
    of them, and with a number every so manyth. The state's own number decides it, so each run takes
    the same ones."""
    if says != "all" and not (says or "4").isdecimal() or says == "0":
        raise ValueError(f"JOBOS_TEST_STATES is {says}. It takes `all` or a number from 1.")
    step = 1 if says == "all" else int(says or 4)
    return frozenset(seed for seed in SEEDS if seed in SHOWED or seed in FOUND or seed > HELD
                     or seed % step == 0)


TAKEN = _in_a_run(os.environ.get("JOBOS_TEST_STATES", ""))

POSIX = os.name == "posix"
ONE_BY_ONE = (paths.dirs({"XDG_DATA_HOME": os.path.abspath("/x")}, home="/h").data.parent
              == Path(os.path.abspath("/x")))
"""Whether variables place each of the three directories by itself, as they do on Linux."""

CLIENT = "c_0123456789ab"
EARLIER = T0 - 36000
"""The beginning of a period of which the person has had the recordings deleted."""

WORKING, PAIRING, RECORDING, RECORD, SETTING, PASS, MINE, LINK, OUTSIDE, DELETED, LIST, DAMAGED = (
    "working file", "pairing", "recording", "record", "setting", "file of a pass",
    "file of the person's", "link", "file outside", "recording that was to be deleted",
    "list of what was to be deleted", "damaged list of what was to be deleted")
WINDOWS = "log of the windows"
"""It stays and goes with the recordings and has sentences of its own. One of a time that was to be
deleted is `DELETED`, as the recordings of that time are."""
ENTRY, STARTS, OTHERS = ("entry at login", "entry at login that can start a role of this home",
                         "entry at login of another home")
APP, BUILD, PICTURE = "file of the application", "file of a build", "picture of the screen"
NOTE = "note about the ring"
TOOL, PLUGIN, ANOTHERS = ("file of the tool", "file of the plugin",
                          "file of a plugin that can be another JobOS's")
OF_AN_AGENT = "file with the settings of an AI agent"

STANDS = {"own": "/opt/py/bin/python3", "gone": "/opt/gone/bin/python3",
          "another's": "/opt/theirs/bin/python3", "changed": "/opt/py/bin/python3",
          "taken out": "/opt/py/bin/python3", "in settings that nobody can read":
          "/opt/py/bin/python3", "in an agent without its command": "/opt/py/bin/python3"}
"""How an entry in an AI agent can stand, each with the Python that it starts: this JobOS made it,
or one that is gone, or another one that is here. The person has changed it or taken it out. Or
JobOS cannot take it out."""

GO, HINDERED = ("own", "gone"), tuple(STANDS)[-2:]
"""The entries that go with a yes, and those that nobody but the person can take out."""

PID = 4711
"""The number of a process, where the list of the programs is one of the test."""

TAKES, GONE, AWAY = "takes it", "has deleted the time", "goes away"
"""What a server does with a recording that it is offered."""

GOES = {"no": (),
        "yes, no": (WORKING, NOTE, PAIRING, DELETED, LIST, ENTRY, APP, BUILD, PLUGIN, PICTURE),
        "yes, yes": (WORKING, NOTE, PAIRING, DELETED, LIST, ENTRY, APP, BUILD, PLUGIN, PICTURE,
                     DAMAGED, RECORDING, WINDOWS, RECORD, SETTING)}
"""What may be gone after each pair of answers. All else is as it was. The list goes no earlier than
what is on it, and one that is damaged no earlier than every recording."""

STATE = ("server.log", "server.log.1", "recorder.log", "client.log.pid", "transcribe.log",
         "transcribe/acme-20260314T1015-0123/far.wav",
         "transcribe/acme-20260314T1015-0123/own/cache.bin", "screen-text/001.jpg",
         "acme-20260314T101500.jpg", "reader-status.json", "reader/jobos-acme/recorder.lock",
         "reader/jobos-acme/frame-ab12cd34/frame.jpg", "capture.json", "portal-token",
         "portal-token.ab_9xy01.tmp", "update.json", "helper.json", "unanswered.json",
         "server.json")

DATA = {"ring/status.json": WORKING, "ring/tracks.json": WORKING, "ring/recorder.lock": WORKING,
        "server.db": RECORD, "server.db.before-0.0.1": RECORD,
        "jobs/acme/meetings/20260314T1015-0123.json": RECORDING,
        f"incoming/{CLIENT}/v-20260314T102000.mkv.0123456789abcdef.part": RECORDING,
        "passes/minutes/notes.db": PASS, "passes/minutes/server.log": PASS}

CONFIG = {"server.json": SETTING, "owner-token": SETTING, "agents.json": SETTING,
          "reader.json": PAIRING}

FRONT = {"config": {"leave-out.json": SETTING, "front/list.json": MINE},
         "state": {**dict.fromkeys(("front/list.json", "front/now.json", "front/sound.json",
                                    "front/icon.json", "front/icon.lock", "icon.log",
                                    "icon.log.1", "icon.log.pid"), WORKING),
                   "leave-out.json": MINE, "front/mine.txt": MINE}}
"""What came with the list of the applications that are left out and with the icon, and beside it
files of the person's under the same names in another place. `State.later` decides which are there,
so that the states before them stayed as they were."""

FETCHED = {**dict.fromkeys(("ffmpeg/ffmpeg.exe", "ffmpeg/ffprobe.exe", "ffmpeg/LICENSE",
                             "ffmpeg/ffmpeg.zip", "ffmpeg/ffmpeg.part"), WORKING),
           "ffmpeg/ffplay.exe": MINE}
"""What an ffmpeg that JobOS has fetched itself puts into the state directory, with what a fetch
that was killed leaves. `State.fetching` decides which of it is there, for the same reason."""

BESIDE = {
    "config": ("mine.txt", "notes/plan.txt", "client.json.bak"),
    "data": ("mine.txt", "notes/plan.txt", "films/summer.mkv", "server.db.old", "ring/mine.txt",
             "jobs/mine.txt", "jobs/acme/mine.txt",
             f"jobs/acme/recordings/{CLIENT}/20260314/mine.txt", f"incoming/{CLIENT}/mine.txt",
             "set-aside/mine.txt", "set-aside/20260313T080000-globex/mine.txt"),
    "state": ("mine.txt", "notes/plan.txt", "server.log.old", "reader/mine.txt",
              "transcribe/mine.txt", "deletions/mine.txt"),
}
"""Files of the person's: at the top, in a directory of their own, and among JobOS's."""

ASKED = {"id": "0" * 32, "first": EARLIER, "last": EARLIER + 300, "asked": EARLIER + 900}
"""An entry of the list of deletions that JobOS could have written."""

LEAVING = ("paired", "unanswered.json", "uploaded.json", "reader-status.json", "deletions.json",
           "recorded-for.json")
"""What leaving a server changes in the state directory, also under a role that runs. The first is
the pairing's own. The others are changed by the last pass of a recorder that is asked to end,
where a deletion that reached to the present is noted to have ended, or where the person keeps the
recordings of the ring."""

NOT_WRITTEN = ("{", "7", {"deletions": [ASKED]}, [ASKED, "x"], [{**ASKED, "id": "x"}],
               [{"id": ASKED["id"], "first": EARLIER, "asked": EARLIER + 900}],
               [{**ASKED, "first": str(EARLIER)}], [{**ASKED, "last": 2 ** 40}],
               [{**ASKED, "first": 0, "last": EARLIER + 1200, "asked": 2 ** 40}],
               [{**ASKED, "first": 0, "last": -1}], [{**ASKED, "names": ["x"], "last": 2 ** 40}],
               [{**ASKED, "first": -5}], [{**ASKED, "request": "later"}])
"""Lists of deletions that no JobOS writes. Some would have every recording removed."""

LINKS = {
    "config": ("mine", "client.json", "reader.json", "agents.json", "server.json"),
    "data": ("mine", "ring/status.json", "ring/tracks.json", "ring/a-20260314T102500.mkv",
             "server.db", "jobs/acme/mine", "set-aside/mine"),
    "state": ("mine", "server.log", "paused", "uploaded.json", "deletions.json", "reader/mine",
              "transcribe/acme-20260314T1015-0123/x", "reader/jobos-acme/x"),
}
"""Where a link can be, some in the place of a file of JobOS's. One stands there only where the
state has nothing else under the name."""

DEEP = "deep"
"""A directory in which the settings of the recorder can have it keep the ring."""

MOVED = {"config": (), "data": ("ring", "jobs", "jobs/acme", "set-aside", "passes"),
         "state": ("reader", "transcribe", "reader/jobos-acme", DEEP)}
"""Directories that can be on another disk, with a link in their place."""

JOBOS = "tech.jobos.recorder"
"""By which macOS knows the helper application."""

WHOLE = ("transcribe/acme-20260314T1015-0123", "screen-text", "reader/jobos-acme")
"""The directories that other programs fill, and that go as a whole."""

BETWEEN = ("", "mine", "jobs", "ring", "reader", "transcribe", "set-aside", "passes/minutes",
           "transcribe/acme-20260314T1015-0123", "jobs/acme/meetings")
"""Where in one of the three directories another one can lie."""


def seen(root):
    """Everything below `root`: of each entry what it is, and what is in it."""
    found = {}
    for at, below, names in os.walk(root):
        for name in (*below, *names):
            path = os.path.join(at, name)
            if os.path.islink(path):
                found[path] = ("link", os.readlink(path))
            elif os.path.isdir(path):
                found[path] = ("directory", "")
            else:
                found[path] = ("file", hashlib.sha256(Path(path).read_bytes()).hexdigest())
    return found


class State:
    """One state of a computer below the directory `at`. The same seed makes the same one there."""

    def __init__(self, test, seed, at):
        made, self.seed = SHOWED.get(seed, (seed, seed))
        self.has_icon = seed > ICON
        if self.has_icon:
            self.seed = 32 * (seed - ICON)
        self.test, self.random, self.at = test, random.Random(made), at
        self.later = random.Random(f"the list and the icon {seed}")
        self.entering = random.Random(f"the entries in AI agents {seed}")
        self.entries = {}       # how the entry of each AI agent stands, by the agent's word
        self.list_of_entries = Path("/")    # JobOS's, of what it has entered
        self.knows = False      # whether the command finds that list
        self.is_shared = False  # whether it finds an entry there that starts another JobOS
        self.is_behind = False  # and whether a link is in its place, or in that of its directory
        self.noting = random.Random(f"the log of the windows {seed}")
        self.fetching = random.Random(f"the ffmpeg of its own {seed}")
        self.shows = False      # whether an icon runs
        self.in_use = set()     # the files that the system does not remove
        self.detached = []      # the directories whose disk is away while the command runs
        self.takes_none = None  # a directory that takes no file and lets none go
        self.locks_none = None  # and one on a disk that locks no file
        self.held_up = False    # whether a look tells that the recorder cannot be ended
        self.is_frozen = False  # whether the recorder does not end when it is asked to
        self.is_paired = False  # as far as the command can see
        self.is_own = False     # whether that is with the server of this home
        self.serves = False     # whether the server runs
        self.heard = False      # and whether it was told, while it ran, that the computer leaves
        self.back = set()       # the roles that somebody has started again and that still run
        self.server_has = set()     # the names of the recordings that are noted as delivered
        self.silent = None      # a deletion that the person is told nothing of any more
        self.is_out = False     # whether the server that it is paired with does not answer
        self.cut = None         # the step at which the person ends the command, and at which call
        self.typed = []         # the options that the command is given
        self.began = T0 - 86400 # when the pairing began
        self.moved = {}         # where the recordings of an earlier one were moved, by their names
        self.waits_at = None    # the ring in which the recorder is, where the settings name another
        self.offered = []       # the names of the recordings that a server was offered
        self.by_itself = 0      # how many of them the recorder offered at its own end
        self.answers = {}       # what the server says of one, where it does not take it
        self.notes_none = False # whether the disk has no room for a note
        self.told_to_hermes = {}        # what `hermes` prints for whoever asks, by its words
        self.list_of_agents = None      # JobOS's, onto which it is put and from which it is taken
        self.untold = ""        # the role of which nobody can tell whether it runs
        self.system = "linux"
        self.tool = None        # the environment of the tool, where uv is there to remove it
        self.may_go = False     # and whether it may
        self.what = {}          # what each file is, by its path
        self.own = set()        # the directories that JobOS has made
        self.told = []          # the state, for whoever reads of a failure
        self.home, self.work = at / "account", at / "work"
        for directory in (self.home, self.work):
            directory.mkdir(parents=True)
        self.environment = {"HOME": str(self.home), "USERPROFILE": str(self.home),
                            "LOCALAPPDATA": str(self.home / "AppData" / "Local"),
                            "XDG_CONFIG_HOME": str(self.home / ".config")}  # systemd's entries
        self.placing = contextlib.nullcontext
        self.temporary = test.temp      # the directory for temporary files of the terminal
        self.unseen = {}        # where pictures are behind a link, by that link
        self.place()

    def chance(self, share):
        return self.random.random() < share

    def seldom(self, share):
        """The chance of what keeps a computer paired, or nothing from being offered. In the states
        about what the server answers that is rare."""
        return self.chance(share / 6 if self.seed > ANSWERS else share)

    # Where the three directories are

    def place(self):
        if TOOLS < self.seed <= PLACED or self.seed > LINKED and self.chance(0.3):
            self.beside_the_tool()
            return
        if PLACED < self.seed <= LINKED or self.seed > LINKED and self.chance(0.4):
            self.placing = lambda: mock.patch.object(paths, "sys", SimpleNamespace(
                platform="darwin"))
            self.told.append("the three are in one directory that JobOS has made")
            return
        named = self.chance(0.7 if self.seed > ENTRIES else 0.3 if ONE_BY_ONE else 0.6)
        if named:
            self.environment["JOBOS_HOME"] = str(self.at / "named home")
            self.told.append("a named home")
        elif ONE_BY_ONE:
            where = {"config": self.home / ".config", "data": self.home / ".local" / "share",
                     "state": self.home / ".local" / "state"}
            if self.chance(0.6):
                one, other = self.random.sample(sorted(where), 2)
                if self.chance(0.4):
                    where[one] = where[other]
                    self.told.append(f"{one} and {other} are one directory")
                else:
                    between = self.random.choice(BETWEEN)
                    where[one] = where[other] / "jobos" / between
                    self.told.append(f"{one} is in {other}/{between}")
            self.environment.update({f"XDG_{name.upper()}_HOME": str(path)
                                     for name, path in where.items()})

    def beside_the_tool(self):
        """Where uv keeps the tool: apart, as one of the three directories, in one of them, or
        around all of them."""
        where = self.random.choice(("apart", "apart", "one of them", "in one", "around")
                                   if ONE_BY_ONE else ("apart", "around"))
        tools = {"config": self.home / ".config", "data": self.home / ".local" / "share",
                 "state": self.home / ".local" / "state"}
        name = self.random.choice(sorted(tools))
        self.tools = {"one of them": tools[name], "in one": tools[name] / "jobos" / "tools"}.get(
            where, self.at / "tools of uv")
        self.tool, self.may_go = self.tools / "jobos", where == "apart"
        if where == "around":
            self.environment["JOBOS_HOME"] = str(self.tool / "home")
        else:
            self.environment.update({f"XDG_{key.upper()}_HOME": str(path)
                                     for key, path in tools.items()})
        self.told.append(f"the tool is {where.replace('one', name)}")

    def of_the_tool(self, dirs):
        """The files of the tool, or those of a JobOS that runs from another directory with the
        tool's Python; and a Hermes agent with the plugin, where the `hermes` command is not found:
        with another JobOS on the account nobody can tell whose the plugin is."""
        real, at = os.path.realpath(self.at), str(self.at)
        self.file(self.at / "uv", MINE)     # a uv that is not there removes nothing
        for name in ("uv-receipt.toml", "bin/jobos", "lib/jobos/cli.py"):
            place = os.path.realpath(self.tool / name)      # one of the three can be a link
            self.file(at + place[len(real):], TOOL,
                      RECEIPT % "" if name == "uv-receipt.toml" else None)
        self.package = self.tool / "lib" / "jobos"
        if self.chance(0.2):
            self.package = self.file(self.at / "a checkout" / "jobos" / "cli.py", MINE).parent
            self.may_go = False
            self.told.append("JobOS runs from another directory")
        another = self.chance(0.4)
        if another:
            self.entry(OTHERS, self.at / "other home")
            self.may_go = False
        agent, listed = self.at / "agent", dirs.config / "agents.json"
        if (self.chance(0.6) and dirs.config.is_dir() and self.can_have(dirs.config)
                and not listed.is_symlink()
                and self.what.get(str(listed), SETTING) == SETTING):
            for name in ("plugin.yaml", "__init__.py"):
                self.file(agent / "plugins" / "jobos" / name, ANOTHERS if another else PLUGIN)
            listed.write_text(json.dumps(
                [{"home": str(agent), "profile": None, "job": "acme"}]), encoding="utf-8")
            self.what[str(listed)] = SETTING
            self.told.append("an agent has the plugin")
            self.looked_at(agent, another)

    def brought_back(self, dirs):
        """A deletion was finished, and is on the list because the server had refused it for good.
        Above `BACK` it is there because the server does its part only now. A disk that was away has
        brought a recording of its stretch back since, and can be away again."""
        path, known = dirs.state / "deletions.json", None
        if (self.chance(0.1 if self.seed > BACK else 0.3)
                or self.what.get(str(path), LIST) != LIST or not dirs.state.is_dir()
                or not (self.ring_is_there() and self.can_have(dirs.state / "deletions"))):
            return
        with contextlib.suppress(OSError):      # as at the end of `fill`
            known = pairing.load(dirs) if self.seed > BACK else None
        first = EARLIER - 3600
        made = deletions.add(dirs, first, first + 300, known)
        deletions.note(dirs, made, here=False, shut=True, **({} if known else {
            "request": deletions.CLOSED, "reason": "too_old", "words": "It is too old.",
            "closed": int(time.time())}))
        self.noted(path)
        self.recording(self.ring, first, what=DELETED)
        self.told.append("a recording of a finished deletion that is there again")
        if known:
            self.told.append("the server has not heard of that deletion yet")
            if not self.runs and self.chance(0.8) and self.ring not in self.detached and not any(
                    self.ring.is_relative_to(one) for one in (dirs.config, dirs.data, dirs.state)):
                self.detached.append(self.ring)
                self.told.append("the disk with the ring is not attached")

    def refused_long_ago(self, dirs):
        """The list has a deletion of which nothing is here. Its server refused it more than a week
        ago, or the computer was not paired. The disk with the recordings can be away."""
        path = dirs.state / "deletions.json"
        if (self.what.get(str(path), LIST) != LIST or not dirs.state.is_dir()
                or not self.can_have(dirs.state / "deletions")):
            return
        made = deletions.add(dirs, EARLIER - 7200, EARLIER - 6900, None)
        self.silent = deletions.note(dirs, made, here=False, shut=True, **self.random.choice(({}, {
            "request": deletions.CLOSED, "reason": "too_old", "words": "It is too old.",
            "closed": int(time.time()) - deletions.SAID_SECONDS})))
        self.noted(path)
        self.told.append("a deletion of which nobody speaks any more")
        if (self.ring_is_there() and not self.runs and self.ring not in self.detached
                and self.chance(0.5) and not any(self.ring.is_relative_to(one) for one in (
                    dirs.config, dirs.data, dirs.state))):
            self.detached.append(self.ring)
            self.told.append("the disk with the ring is not attached")

    def of_hermes(self, dirs):
        """A Hermes agent has the plugin, and `hermes` tells whose it is: its settings name the
        files of this JobOS by their real places, or those of another one. JobOS's list can have
        it."""
        if self.chance(0.3):
            return
        another, agent, listed = self.chance(0.3), self.at / "agent", dirs.config / "agents.json"
        for name in ("plugin.yaml", "__init__.py"):
            self.file(agent / "plugins" / "jobos" / name, OUTSIDE if another else PLUGIN)
        there = Path(os.path.realpath(self.at / "other home"))
        own = {key: str(there / Path(path).name) if another else os.path.realpath(path)
               for key, path in hermes.own_files(dirs).items()}
        self.told_to_hermes = {"config path": str(agent / "config.yaml"),
                               f"config get {hermes.ENTRY}.settings --json": json.dumps(own),
                               "config get plugins.enabled --json": '["jobos"]'}
        self.list_of_agents = str(listed)
        self.told.append(f"an agent has the plugin{' of another JobOS' * another}")
        listing_it = (self.chance(0.5) and dirs.config.is_dir() and self.can_have(dirs.config)
                      and self.what.get(str(listed), SETTING) == SETTING
                      and not listed.is_symlink())
        if listing_it:
            listed.write_text(json.dumps([{"home": str(agent), "profile": None, "job": "acme"}]),
                              encoding="utf-8")
            self.what[str(listed)] = SETTING
            self.told.append("which is on the list")
        self.looked_at(agent, another, known=listing_it or not another)

    def of_ai_agents(self, dirs, links):
        """AI agents have settings of their own, into which JobOS has entered a job (`STANDS`). Its
        list of the entries can be on another disk, with a link in its place."""
        self.test.agent_commands.clear()
        self.test.have_jobos.clear()
        self.test.have_jobos.add(STANDS["another's"])
        if self.entering.random() < 0.5:
            return
        self.list_of_entries = connect.entries_file(dirs)
        for word in self.entering.sample(("cursor", "vscode", "gemini", "claude-code"),
                                         self.entering.choice((1, 1, 2))):
            command, how = connect_support.COMMANDS.get(word), self.entering.choice([*STANDS])
            if how == "in an agent without its command" and not command:
                how = "own"
            agent, was = connect.AGENTS[word], connect_support.SETTINGS[word]
            file = Path(agent.place())
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_text(was, encoding="utf-8")
            self.test.agent_commands.add(command)
            with mock.patch.object(self.test, "python", STANDS[how]):
                connect.enter(dirs, connect.of(agent, "acme"))
            if how == "in an agent without its command":
                self.test.agent_commands.discard(command)
            file.write_text({"changed": file.read_text(encoding="utf-8").replace(
                '"acme"', '"acme", "more"'), "taken out": was,
                "in settings that nobody can read": "{"}.get(
                    how, file.read_text(encoding="utf-8")), encoding="utf-8")
            self.entries[word], self.what[str(file)] = how, OF_AN_AGENT
            self.told.append(f"an entry in {agent.name}, {how}")
        self.note(self.list_of_entries, WORKING)
        if links and self.entering.random() < 0.1:
            there = self.at / "my list.json"
            self.list_of_entries.rename(there)
            self.what[str(there)] = OUTSIDE
            self.link(self.list_of_entries, there)

    def looked_at(self, agent, another, known=True):
        """An agent has looked at pictures in the temporary directory that Hermes gives its tools,
        and one of another kind in that of the terminal, which can be the same. Files of the
        person's are beside them, and a link can be on the way. The first go with the plugin, so
        they stay where it is another JobOS's and where the agent is not `known`, unless they are in
        the terminal's directory."""
        if self.seed <= SEEN:
            return
        given, top = agent / "cache" / "scratch", agent / "cache" / "scratch" / "jobos-screens"
        self.temporary = given if self.chance(0.15) else self.at / "temporary"
        stay = another if known else self.temporary != given
        for directory, those in ((top, OUTSIDE if stay else PICTURE), (
                self.temporary / "jobos-screens",
                OUTSIDE if stay and self.temporary == given else PICTURE)):
            for name in ("acme/screen-1773483300.jpg", "acme/c_0123456789ab-1773483600.jpg",
                         "globex/screen-1773483300.4711.tmp", "screen-1773483300.jpg"):
                if self.chance(0.6):
                    self.file(directory / name, those)
            for name in ("acme/holiday.jpg", "mine.txt", "My Photos/screen-1773483300.jpg"):
                if self.chance(0.3):
                    self.file(directory / name, OUTSIDE)
        self.temporary.mkdir(parents=True, exist_ok=True)
        self.own -= {str(one) for one in (given.parent, given, self.temporary, top / "My Photos")}
        self.told.append("which has looked at pictures")
        link = self.random.choice((given.parent, given, top))
        if POSIX and self.temporary != given and link.is_dir() and self.chance(0.25):
            there = self.at / "disk of the pictures"
            link.rename(there)
            self.link(link, there)
            for name in [one for one in self.what if Path(one).is_relative_to(link)
                         and one != str(link)]:
                del self.what[name]
                self.what[str(there / Path(name).relative_to(link))] = OUTSIDE
            if known and top.is_dir():
                self.unseen[str(link)] = top

    @property
    def lists(self):
        """The lists of JobOS's from which a removal takes what it has taken out elsewhere."""
        return self.list_of_agents, str(self.list_of_entries)

    @contextlib.contextmanager
    def entered(self):
        """Have this process be on that account, in the directory `work`."""
        with mock.patch.dict(os.environ, self.environment), self.placing():
            if "JOBOS_HOME" not in self.environment:
                os.environ.pop("JOBOS_HOME", None)
            self.dirs = paths.dirs()
            self.test.here = self.work
            yield self

    # What is in them

    def file(self, path, what, text=None):
        """Write a file, and note what it is. Where two directories are one, a name of both is the
        one that is asked about."""
        path = Path(path)
        if self.what.get(str(path)) in (SETTING, RECORD) or os.path.lexists(path) and what != MINE:
            return path
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"{what} {path.name}\n" if text is None else text, encoding="utf-8")
        self.note(path, what)
        return path

    def note(self, path, what):
        self.what[str(path)] = what
        if what not in (MINE, TOOL):
            self.own.update(str(above) for above in Path(path).parents)

    def recording(self, where, start=T0, track="v", what=RECORDING):
        path = self.test.recording(track, start, where, size=self.random.randrange(900, 1100))
        self.note(path, what)
        return path

    def fill(self):
        dirs = paths.prepare(self.dirs)
        # Where a directory takes no change, nothing else is out of the ordinary.
        seed = self.seed if self.seed <= NO_CHANGE else 0
        self.own.update(map(str, (dirs.config, dirs.data, dirs.state)))
        if self.chance(0.4):
            shutil.copyfile(self.test.records, dirs.data / "server.db")
            self.note(dirs.data / "server.db", RECORD)
        self.settings(dirs)
        for name, what in CONFIG.items():
            if self.chance(0.6):
                self.file(dirs.config / name, what, "[]" if name == "agents.json" else "{}")
        for name, what in DATA.items():
            if self.chance(0.6):
                self.file(dirs.data / name, what, "{}" if name.endswith(".json") else None)
        for name in STATE:
            if self.chance(0.6):
                self.file(dirs.state / name, WORKING, "{}" if name.endswith(".json") else None)
        in_one = os.path.realpath(dirs.config) == os.path.realpath(dirs.state)
        for name, those in FRONT.items():
            for path, what in those.items():
                if (self.later.random() < (0.6 if what != MINE else 0.2)
                        and not (in_one and what == MINE and path.endswith(".json"))):
                    self.file(getattr(dirs, name) / path, what,
                              "{}" if path.endswith(".json") else None)
        if self.fetching.random() < 0.3:
            for path, what in FETCHED.items():
                if self.fetching.random() < 0.6:
                    self.file(dirs.state / path, what)
        self.windows(dirs, T0, WINDOWS)
        self.recordings(dirs)
        self.pair(dirs)
        for name, beside in BESIDE.items():
            for path in beside:
                if self.chance(0.2):
                    self.file(getattr(dirs, name) / path, MINE)
        self.of_ai_agents(dirs, links=POSIX and seed)
        if POSIX and seed:
            self.links(dirs)
        for name in ("config", "data", "state") if seed else ():
            if self.seldom(0.06):
                self.absent(name)
        self.runs = self.ring is not None and self.chance(0.9 if SHUT < seed <= SEEN else 0.5)
        if self.runs:
            self.told.append("a recorder runs")
        if WAITS < seed <= KEPT:
            self.elsewhere(dirs)
        if seed > FURTHER:
            self.further(dirs)
        if seed > UNTOLD:
            self.of_the_roles()
        if ENTRIES < seed <= MACS:
            self.at_login()
        if MACS < seed <= TOOLS:
            self.of_a_mac(dirs)
        if self.tool:
            self.of_the_tool(dirs)
        elif HELD < seed <= CUT:
            self.at_login()
        elif seed > PLACED:
            self.random.choice((self.at_login, lambda: self.of_a_mac(dirs)))()
        if (LINKED < seed <= SHUT or seed > SEEN) and POSIX and not self.tool:
            self.of_hermes(dirs)
        if OWN < seed <= SEEN:
            self.own_server(dirs)
        if SHUT < seed <= OWN or (
                seed > OWN and self.seldom(0.3) and not self.waits_at):
            self.shut_off(dirs)
        if seed > LINKED:
            self.brought_back(dirs)
        if seed > LONG_AGO:
            self.refused_long_ago(dirs)
        if self.seed > ANSWERS:
            self.of_the_server(dirs)
        if seed > HELD:
            self.unfinished()
        if self.seed > NO_CHANGE:
            self.no_change(dirs)
        if self.has_icon:
            self.of_the_icon()
        with contextlib.suppress(OSError):      # a link to something else in the place of its file
            self.is_paired = pairing.load(dirs) is not None and not self.is_away(dirs.config)
        if (seed > UNTOLD and self.runs
                and self.seldom(0.5 if OWN < seed <= SEEN else 0.2)):
            self.is_frozen = True
            self.told.append("which does not end")

    def elsewhere(self, dirs):
        """A recorder is at work in the default ring, and has noted that. The settings name another
        one: it waits for the disk of that, or they were changed since it was started. The system
        does not show for which home it runs, as on a Mac."""
        there, note = dirs.data / "ring", pairing.ring_note(dirs)
        if (self.ring == there or not (self.can_have(there) and self.can_have(dirs.state))
                or LINK in map(self.what.get, map(str, (there / "status.json", note)))):
            return
        there.mkdir(parents=True, exist_ok=True)
        for path, held in ((there / "status.json", {"pid": PID}), (note, {"ring": str(there)})):
            files.write_json(path, held)
            self.note(path, WORKING)
        self.runs, self.waits_at = True, there
        self.told.append("a recorder is at work in the default ring")

    def further(self, dirs):
        """What the later states have beside what the first ones can have."""
        if self.can_have(dirs.state):
            if self.chance(0.4):
                self.file(dirs.state / "play" / "jobos-play-acme-1773483300-ab_9xy01.mp4", WORKING)
            if self.chance(0.1):
                self.file(dirs.state / "play" / "mine.mp4", MINE)
            path = dirs.state / "deletions.json"
            if not os.path.lexists(path) and self.can_have(dirs.state / "deletions"):
                damaged = [self.damaged_list] * (2 if self.seed <= ANSWERS else 0)
                self.random.choice((self.deleted_on_the_server, self.deleted_up_to_now,
                                    *damaged, lambda *_: None))(dirs, path)
        there = [path for path, what in self.what.items() if what in (RECORDING, DELETED)]
        if there and self.chance(0.2):
            self.in_use = set(self.random.sample(sorted(there), 1))
            self.told.append(f"{Path(*self.in_use).relative_to(self.at)} is in use")
        if (self.ring_is_there() and (not self.runs or self.waits_at) and self.seldom(
                3 if self.waits_at else 0.5) and not any(
                self.ring.is_relative_to(one) for one in (dirs.config, dirs.data, dirs.state))):
            self.detached.append(self.ring)
            self.told.append("the disk with the ring is not attached")

    def of_the_roles(self):
        """A role runs, does not run, or cannot be told."""
        if self.seldom(0.5) and not self.waits_at:
            self.untold = self.random.choice(uninstall.ROLES)
            self.runs = self.runs and self.untold != "client"
            self.told.append(f"nobody can tell whether the {self.untold} runs")

    def of_the_icon(self):
        """An icon runs or does not, and something starts one at login: this home's, that of
        another home, or something of the person's under a name that JobOS gives."""
        self.shows = self.later.random() < 0.6
        self.told.append(f"an icon {'runs' if self.shows else 'does not run'}")
        home = self.environment.get("JOBOS_HOME")
        what, where, command = self.later.choice((
            (ENTRY, home, None), (ENTRY, home, None), (ENTRY, home, None),
            (OTHERS, self.at / "other home", None), (STARTS, home, "/x/start the icon of mine")))
        if self.system != "darwin" and (what != STARTS or not self.has_no_answer()):
            self.entry(what, where, command, "icon")

    def has_no_answer(self):
        """Whether the command does not come to its end or is given again. What holds the files of a
        state is then put right, and nothing here does that for the entry of an icon."""
        return self.cut is not None or self.takes_none is not None

    def at_login(self):
        """What starts a role at login: for this home, as it is written now or by another path to
        it; for another home; and something of the person's under a name that JobOS gives."""
        home = self.environment.get("JOBOS_HOME")
        if home and POSIX and self.chance(0.5):
            self.by_another_path(home)
        if self.chance(0.3):
            self.entry(STARTS, home, "/x/start the server of mine")
        if self.chance(0.6):
            self.entry(ENTRY, home)
        if self.chance(0.3):
            self.entry(OTHERS, self.at / "other home")

    def entry(self, what, home, command=None, role=None):
        role = role or self.random.choice(uninstall.ROLES)
        with mock.patch.dict(os.environ, {"JOBOS_HOME": str(home)} if home else {}):
            way = autostart._way(role)
            if way.path.exists():
                return
            text = way.text()
        if command:
            text = re.sub("^ExecStart=.*$", f"ExecStart={command}", text, flags=re.M)
        self.file(way.path, what, text)
        self.told.append(f"{way.unit} starts the {role}: {what}")

    def of_a_mac(self, dirs):
        """The helper application, others of its name, and what builds left that were ended."""
        self.system, mine = "darwin", self.home / "Applications"
        if self.chance(0.7):
            ours = self.chance(0.7)
            self.application(mine / "JobOS.app", APP if ours else MINE, JOBOS if ours else "com.x")
        if self.chance(0.4):
            self.application(self.at / "of the Mac" / "JobOS.app", MINE,
                             self.random.choice((JOBOS, "com.x")))
        for name in ("ab_9xy01", "mine0000")[:self.random.randrange(3)]:
            build = mine / f".jobos-build-{name}"
            more = self.random.choice(("", "", "replaced", "mine.txt", "out/x", "a link", "empty"))
            what = MINE if more else BUILD
            for source in ("JobOS.swift", "build.sh"):
                self.file(build / source, what)
            if self.chance(0.5):
                self.file(build / "out/JobOS.app/Contents/MacOS/JobOS", what)
            if more == "replaced":
                self.application(build / "replaced", MINE, "com.x")
            elif more == "a link" and POSIX:
                self.link(build / "Info.plist", self.at / "elsewhere")
            elif more == "empty":
                (build / "mine").mkdir()
            elif more:
                self.file(build / more, MINE)
            self.told.append(f"a build with {more or 'nothing else in it'}")
        settings = dirs.config / "recorder.json"
        if self.what.get(str(settings)) == SETTING and self.chance(0.5):
            held = json.loads(settings.read_text(encoding="utf-8") or "0") if (
                "damaged settings" not in self.told) else None
            place = dirs.state / self.random.choice(WHOLE) / "JobOS.app"
            if held is not None and self.can_have(place.parent) and not place.exists():
                self.application(place, MINE, "com.x")
                settings.write_text(json.dumps(
                    {**held, "app": str(place / "Contents" / "MacOS" / "JobOS")}), encoding="utf-8")
                self.told.append(f"the settings name {place.relative_to(self.at)}")

    def application(self, place, what, identifier):
        for name, held in (("MacOS/JobOS", None), ("Info.plist", plistlib.dumps(
                {"CFBundleIdentifier": identifier}).decode())):
            self.file(place / "Contents" / name, what, held)
        self.told.append(f"an application {place.relative_to(self.at)} of {identifier}")

    @property
    def stays(self):
        """Whether everything stays that a role can use, but for what a leaving takes."""
        return self.untold or STARTS in self.what.values()

    def shut_off(self, dirs):
        """The state directory cannot be used any more, with what a recorder needs of it: its disk
        was taken away, it takes no file, or its disk locks none."""
        how = self.random.choice(("away", "takes none", "locks none"))
        with contextlib.suppress(OSError):      # as at the end of `fill`
            self.held_up = pairing.load(dirs) is not None and (self.runs or self.untold == "client")
        if how == "away" and POSIX:
            path = dirs.state.parent if self.chance(0.4) else dirs.state
            self.move(path, self.at / "disk of the state", around=dirs.state)
            if not path.is_symlink():
                self.move(dirs.state, self.at / "disk of the state")
            disk = self.at / "disk of the state"
            if disk.is_dir():
                self.detached.append(disk)
                self.told.append("which is on a disk that is not attached")
                # Nobody sees a pairing that is on it, or what only a link on it leads to.
                self.held_up = self.held_up and not self.is_away(dirs.config)
                ways = [os.path.realpath(one) for one in disk.rglob("*") if one.is_symlink()]
                self.what.update({name: OUTSIDE for name, what in self.what.items()
                                  if what == LINK and any(map(Path(name).is_relative_to, ways))})
                return
        if how == "takes none" and POSIX and os.getuid():
            self.takes_none = next(one for one in (dirs.state, *dirs.state.parents)
                                   if one.is_dir())
            self.told.append(f"{self.takes_none.relative_to(self.at)} takes no file")
            return
        self.held_up = False        # nobody can see that before
        self.takes_none = None
        self.locks_none = dirs.state
        self.told.append("the state directory is on a disk that locks no file")

    def no_change(self, dirs):
        """One directory takes no change, as on a disk that can only be read: that of the ring, the
        state directory, that of the settings, or one in which the server has recordings. That
        there is no room for a note as well is not among these states. Windows and root have no
        directory of the kind, and there it is a computer like any other."""
        if not (POSIX and os.getuid()):
            return
        there = [one for one in (
            self.ring, self.ring, dirs.state, dirs.config,
            dirs.data / "jobs" / "acme" / "recordings" / CLIENT / "20260314") if one.is_dir()]
        self.takes_none = self.random.choice(there)
        self.told.append(f"{self.takes_none.relative_to(self.at)} takes no change")

    def wrote(self, now):
        """Take up what the command has written itself, by what each of those files is."""
        kinds = {"deletions.json": LIST, "uploaded.json": NOTE, "recorded-for.json": NOTE}
        for path, (kind, _) in now.items():
            if kind == "file":
                self.what.setdefault(path, kinds.get(os.path.basename(path), WORKING))

    def own_server(self, dirs):
        """The server of this home, with which the computer is paired, has a recording of it. It
        runs or does not, and can be started at login. The pairing can be one that nobody can
        remove, because the settings directory takes no change."""
        archive = dirs.data / "jobs" / "acme" / "recordings" / CLIENT / "20260314"
        records = dirs.data / "server.db"
        with contextlib.suppress(OSError):      # as at the end of `fill`
            self.is_own = (pairing.load(dirs) is not None and self.can_have(archive)
                           and self.what.get(str(records), RECORD) == RECORD)
        if not self.is_own:
            return
        self.recording(archive, T0 + 3300)
        shutil.copyfile(self.test.records, records)
        self.note(records, RECORD)
        self.serves = self.untold != "server" and self.chance(0.7)
        self.told.append(f"its own server, which {'runs' if self.serves else 'does not run'}")
        if self.system == "linux" and self.chance(0.5):
            self.entry(ENTRY, self.environment.get("JOBOS_HOME"), role="server")
        if POSIX and os.getuid() and self.chance(0.3) and dirs.config.is_dir():
            self.takes_none = dirs.config
            self.told.append("the settings directory takes no change")

    def by_another_path(self, home, role=None):
        way = self.at / "another way"
        if not os.path.lexists(way):
            os.symlink(home, way)
            self.what[str(way)] = LINK
        self.entry(STARTS, way, role=role)

    def unfinished(self):
        """The removal does not come to its end, and the server does not answer. So what is in the
        ring and was not delivered before is had by no server. Either an entry that the command
        leaves starts a role of this home, by another path to it or in a way that JobOS does not
        have, and the files stay. Or the person ends the command, at one of its steps after the
        pairing has ended."""
        self.is_out = True
        self.told.append("the server does not answer")
        if self.seed <= CUT:
            home = self.environment.get("JOBOS_HOME")
            for role in self.random.sample(uninstall.ROLES, 2):
                if STARTS in self.what.values():
                    break
                if home and POSIX:
                    self.by_another_path(home, role)
                else:
                    self.entry(STARTS, home, "/x/start the server of mine", role)
            return
        self.cut = self.random.choice((
            ("_end_server", 0), ("_end_reader", 0), ("_remove_application", 0),
            ("_leave_agents", 0), ("_end_roles", 0), ("_remove_files", 0),
            *(("_take", number) for number in range(6)), ("_drop_directories", 0),
            ("_started_since", 0), ("_may_remove_the_tool", 0)))
        self.told.append("a Ctrl-C at `%s`, call %d after the pairing has ended" % self.cut)

    def of_the_server(self, dirs):
        """More recordings wait. Of some the server says that it has deleted their time itself, and
        it can go away under the offer. On a full disk nothing of that can be noted."""
        if self.ring_is_there():
            for number in range(self.random.randrange(1, 5)):
                path = self.recording(self.ring, T0 + 6000 + 300 * number)
                answer = self.random.choice((TAKES, TAKES, GONE, AWAY))
                if answer != TAKES:
                    self.answers[path.name] = answer
                    self.told.append(f"{path.name}, of which the server {answer}")
        if self.seed <= NO_CHANGE and self.chance(0.4):
            self.notes_none = True
            self.told.append("there is no room for a note")

    def earlier(self):
        """The names of the recordings in the ring that were made before this pairing began, which
        are delivered under none. Without the note of that nobody can tell."""
        if "no state" in self.told:
            return set()
        return {os.path.basename(path) for path, what in self.what.items() if what == RECORDING
                and os.path.dirname(path) == str(self.ring)
                and ring.parse_name(os.path.basename(path))[1] < self.began}

    @property
    def is_off(self):
        """Whether the server that the computer is paired with does not answer: this computer's own
        one that does not run, or another (`is_out`)."""
        return self.is_out or self.is_own and not self.serves and self.untold != "server"

    def answer(self, name):
        """What the server does with this recording."""
        return AWAY if self.is_off else self.answers.get(name, TAKES)

    def is_away(self, path):
        return any(Path(os.path.realpath(path)).is_relative_to(os.path.realpath(one))
                   for one in self.detached)

    @contextlib.contextmanager
    def disk(self):
        """What the command meets of the disks: one that is not attached, a directory that takes no
        file and lets none go, a disk that locks no file, and one without room for a note. They are
        as they were afterward."""
        lock, write = supervisor._lock, files.write_json

        def writes(path, *more, **how):
            if self.notes_none and Path(path).is_relative_to(self.dirs.state):
                raise OSError(errno.ENOSPC, os.strerror(errno.ENOSPC), str(path))
            return write(path, *more, **how)

        def locks(runtime, held):
            if self.locks_none and Path(held.name).is_relative_to(self.locks_none):
                raise OSError(errno.ENOLCK, os.strerror(errno.ENOLCK))
            lock(runtime, held)

        for one in self.detached:
            one.rename(f"{one}, away")
        if self.takes_none:
            self.takes_none.chmod(0o500)
        try:
            with mock.patch.object(supervisor, "_lock", locks), \
                    mock.patch.object(files, "write_json", writes):
                yield
        finally:
            if self.takes_none:
                with contextlib.suppress(FileNotFoundError):
                    self.takes_none.chmod(0o700)
            for one in self.detached:
                Path(f"{one}, away").rename(one)

    def can_have(self, directory):
        """Whether JobOS would write into a directory of the state: no link is on the way to it."""
        there = next(one for one in (directory, *directory.parents) if os.path.lexists(one))
        return self.is_real(there) and there.is_dir()

    def ring_is_there(self):
        return (self.ring is not None and self.ring.is_dir() and self.is_real(self.ring)
                and self.what.get(str(self.dirs.config / "recorder.json")) != LINK)

    def noted(self, path, what=LIST):
        self.note(path, what)
        if (path.parent / "deletions").is_dir():
            self.note(path.parent / "deletions" / "recorder.lock", WORKING)

    def deleted_on_the_server(self, dirs, path):
        """The recorder has learned that from the server and could not remove the recording."""
        if self.ring_is_there():
            gone = self.recording(self.ring, EARLIER + 600, what=DELETED)
            self.test.deleted_on_the_server(gone)
            self.noted(path)
            self.told.append("a recording that was deleted on the server")

    def deleted_up_to_now(self, dirs, path):
        """The command was ended half a minute ago, before it had seen where its stretch ends, and
        the person has paused the recording. What came since then was not to be deleted."""
        if self.ring_is_there() and self.can_have(dirs.state / "paused"):
            now = int(time.time())
            self.recording(self.ring, now - 1800, what=DELETED)
            self.windows(dirs, now - 1800, DELETED)
            os.utime(self.recording(self.ring, now - 20), (now, now))   # and not in the future
            made = deletions.add(dirs, now - 3600, None, None)
            files.write_json(path, [{**asdict(made), "asked": now - 30}])
            self.noted(path)
            if not os.path.lexists(dirs.state / "paused"):
                pairing.pause(dirs.state / "paused")
                self.note(dirs.state / "paused", WORKING)
            self.told.append("a deletion up to now that was broken off")

    def damaged_list(self, dirs, path):
        held = self.random.choice(NOT_WRITTEN)
        self.file(path, DAMAGED, held if isinstance(held, str) else json.dumps(held))
        self.told.append(f"a list of deletions that holds {json.dumps(held)}")

    def settings(self, dirs):
        """The recorder's settings. They can name places for its files that are JobOS's, somebody
        else's or no whole path, and they can be damaged."""
        self.ring = dirs.data / "ring"
        self.films = self.at / "films"
        self.outside = self.at / "disk" / "logs"
        for name in ("status.json", "what.log", "capture.json", "mine.txt"):
            self.file(self.outside / name, OUTSIDE)
        path = dirs.config / "recorder.json"
        if self.seed > NO_CHANGE:
            if self.chance(0.5):
                self.ring = self.films
                self.file(path, SETTING, json.dumps({"root": str(self.ring)}))
                self.told.append("a ring outside")
            return
        for directory in (self.work, self.home):
            # Where a path that is not whole would lead from there.
            self.recording(directory / "recordings", what=OUTSIDE)
            self.recording(directory / "recordings", EARLIER, what=OUTSIDE)
        if self.chance(0.35):
            return
        if self.seldom(0.15):
            self.file(path, SETTING, self.random.choice(("{", "[]", "7")))
            self.told.append("damaged settings")
            return
        settings = {}
        if self.chance(0.7):
            root = self.random.choice((self.films, self.films, "recordings", 7,
                                       dirs.state / "old ring", dirs.config / "ring", self.ring,
                                       dirs.state / DEEP / "ring"))
            settings["root"] = root if root == 7 else str(root)
            if isinstance(root, Path):
                self.ring = root
            else:
                self.ring = None
        for key, places in (
                ("status_path", (self.outside / "status.json", dirs.data / "server.db",
                                 dirs.state / "mine.json", "status.json")),
                ("log_path", (self.outside / "what.log", dirs.config / "owner-token",
                              dirs.state / "mine.log", "what.log")),
                ("state_dir", (self.outside, dirs.data, "beside"))):
            if self.chance(0.4):
                settings[key] = str(self.random.choice(places))
                if settings[key] in (str(dirs.state / "mine.json"), str(dirs.state / "mine.log")):
                    self.file(settings[key], MINE)
        self.file(path, SETTING, json.dumps(settings))
        self.told.append(f"settings {json.dumps(settings)}")

    def windows(self, dirs, start, what):
        """In most states a file of the log of the windows, which begins in the second `start` and
        was written just now, as one is that was brought back from a copy. No deletion finds one
        that lies in another place than the recorder's settings name."""
        if self.noting.random() < 0.6 and (
                what == WINDOWS or leave_out.kept_in(dirs) == dirs.state):
            self.file(dirs.state / "front" / front_log.file_name(start), what)

    def recordings(self, dirs):
        """Recordings in the ring, in the archive, set aside, and where a ring once was."""
        if self.films == self.ring:
            self.file(self.films / "summer.mkv", OUTSIDE)
            self.file(self.films / "status.json", OUTSIDE)
        for place in filter(None, dict.fromkeys((dirs.data / "ring", self.ring))):
            for number in range(self.random.randrange(4)):
                self.recording(place, T0 + 300 * number)
        aside = dirs.data / "set-aside" / "20260313T080000-globex"
        for place, share in ((aside, 0.5), (dirs.state / "old ring", 0.25), (dirs.state, 0.15),
                             (dirs.config / "old", 0.1),
                             (dirs.data / "jobs" / "acme" / "recordings" / CLIENT / "20260314",
                              0.6)):
            if self.chance(share):
                self.recording(place, T0 + 3000)
        if self.chance(0.3):
            deletions.add(dirs, EARLIER, EARLIER + 300, None)
            self.note(dirs.state / "deletions.json", LIST)
            self.note(dirs.state / "deletions" / "recorder.lock", WORKING)
            self.told.append("a deletion that was not finished")
            self.recording(aside, EARLIER, what=DELETED)
            self.windows(dirs, EARLIER, DELETED)
            if self.ring:
                self.recording(self.ring, EARLIER, what=DELETED)

    def pair(self, dirs):
        """A pairing, some of the ring delivered under it. Or what is left of one."""
        if self.seed > HELD or self.chance(0.9 if self.seed > SHUT else 0.5):
            pairing.save(dirs, pairing.Pairing("http://192.0.2.10:8760", CLIENT, TOKEN,
                                               {"slug": "acme", "name": "Acme Ltd"}))
            if BEGUN < self.seed <= WAITS:
                self.began = T0 + self.random.choice((200, 500, 6200))
                self.told.append(f"a pairing that began at {self.began - T0} seconds")
            begins(dirs, self.began)
            self.note(dirs.config / "client.json", PAIRING)
            self.note(dirs.state / "paired", WORKING)
            there = ring.list_segments(self.ring) if self.ring else []
            has = {one.name: uploader._mark(one) for one in there
                   if self.chance(0.5) and one.start >= self.began}
            self.server_has = {*has}
            files.write_json(client_run.uploaded_file(dirs), has)
            for path in (pairing.recorded_for_file(dirs), client_run.uploaded_file(dirs)):
                self.note(path, NOTE)
            self.told.append("paired")
        elif self.chance(0.3):
            self.file(dirs.config / "client.json", PAIRING, "damaged")

    # Links

    def links(self, dirs):
        elsewhere = self.at / "elsewhere"
        self.file(elsewhere / "status.json", OUTSIDE)
        self.file(elsewhere / "paired", OUTSIDE)
        self.recording(elsewhere, what=OUTSIDE)
        self.recording(elsewhere, EARLIER, what=OUTSIDE)
        for name, below in MOVED.items():
            for path in below:
                if self.seldom(0.5 if path == DEEP else 0.08):
                    self.move(getattr(dirs, name) / path, self.at / "disk" / path.replace("/", "-"))
        for name in ("config", "data", "state"):
            if self.seldom(0.08):
                other = self.random.choice([one for one in ("config", "data", "state")
                                            if one != name])
                away = self.random.choice((self.at / "disk" / name, self.at / "disk" / name,
                                           getattr(dirs, other) / f"moved {name}"))
                self.move(getattr(dirs, name), away)
        for _ in range(self.random.randrange(4 if self.seed <= ANSWERS else 2)):
            name = self.random.choice(sorted(LINKS))
            path = getattr(dirs, name) / self.random.choice(LINKS[name])
            target = self.random.choice((
                elsewhere, elsewhere / "status.json", elsewhere / "v-20260314T101500.mkv",
                dirs.data, dirs.data / "server.db", dirs.config / "server.json", dirs.state,
                dirs.state / "server.log", self.at / "nowhere"))
            if path.parent.is_dir() and not os.path.lexists(path) and self.is_real(path.parent):
                self.link(path, target)

    def is_real(self, directory):
        """Whether no link is on the way to a directory of the state."""
        return os.path.realpath(directory) == os.path.join(os.path.realpath(self.at),
                                                           directory.relative_to(self.at))

    def link(self, path, target):
        os.symlink(target, path)
        self.what[str(path)] = LINK
        self.told.append(f"a link {path.relative_to(self.at)} to {target.relative_to(self.at)}")

    def move(self, path, away, around=None):
        """Have a directory be at another place, with a link to it in its own. What is in it is
        outside then, or, in another of the three directories, under a name that JobOS does not
        give. One in which one of the three lies stays, unless that one is `around`."""
        three = (self.dirs.config, self.dirs.data, self.dirs.state)
        if (not path.is_dir() or not self.is_real(path) or os.path.lexists(away)
                or path in three and any(one != path and (one.is_relative_to(path)
                                                          or path.is_relative_to(one))
                                         for one in three)
                or any(one == path for one in three if one != path)
                or any(one not in (path, around) and one.is_relative_to(path) for one in three)
                or sum(one in (path, around) for one in three) > 1):
            return
        within = any(away.is_relative_to(one) and not one.is_symlink() for one in three)
        if not within and any(away.is_relative_to(one) for one in three):
            return
        away.parent.mkdir(parents=True, exist_ok=True)
        path.rename(away)
        for name, what in list(self.what.items()):
            if Path(name).is_relative_to(path):
                now = str(away / Path(name).relative_to(path))
                self.what[now] = (what if what == LINK else
                                  RECORDING if within and what in (RECORDING, DELETED)
                                  and ring.parse_name(Path(now).name) else
                                  MINE if within else OUTSIDE)
                del self.what[name]
        self.own -= {name for name in self.own if Path(name).is_relative_to(path)}
        self.link(path, away)

    def absent(self, name):
        """One of the three directories is not there."""
        path = getattr(self.dirs, name)
        others = [one for one in (self.dirs.config, self.dirs.data, self.dirs.state)
                  if one != path]
        if (len(others) < 2 or not path.is_dir() or path.is_symlink() or not self.is_real(path)
                or any(one.is_relative_to(path) for one in others)):
            return
        shutil.rmtree(path)
        self.what = {one: what for one, what in self.what.items()
                     if not Path(one).is_relative_to(path)}
        self.told.append(f"no {name}")
        if name == "state":         # the list of the deletions with it
            self.what = {one: RECORDING if what == DELETED else what
                         for one, what in self.what.items()}
        if not (self.dirs.config / "recorder.json").exists():
            # Nothing tells any more that the recorder had kept something there, and no deletion
            # is for what is there.
            before, self.ring = self.ring, self.dirs.data / "ring"
            if before != self.ring:
                self.server_has = set()     # it has files of these names, and none of this ring
            self.what = {one: OUTSIDE if Path(one).parent == self.films else
                         RECORDING if what == DELETED and Path(one).parent == before != self.ring
                         else what for one, what in self.what.items()}

    def settled(self):
        """What each file is at last. A directory that another program fills is all the person's
        where something of theirs is in it, or where a pass keeps its files around it."""
        dirs, passes = self.dirs, os.path.realpath(self.dirs.data / "passes")
        if dirs.config == dirs.state and self.what.get(str(dirs.config / "server.json")) == WORKING:
            self.what[str(dirs.config / "server.json")] = SETTING
        for name in WHOLE:
            whole = dirs.state / name
            if dirs.state.is_symlink() or not self.is_real(dirs.state) or not whole.is_dir() \
                    or whole.is_symlink():
                continue
            tables = [one for one in (dirs.config, dirs.data)       # what is in them has its own
                      if one.is_relative_to(whole) and one != whole]
            inside = [path for path in self.what if Path(path).is_relative_to(whole)
                      and not any(Path(path).is_relative_to(one) for one in tables)]
            three = any(Path(os.path.realpath(one)).is_relative_to(os.path.realpath(whole))
                        for one in (dirs.config, dirs.data, passes) if os.path.lexists(one))
            if (three or os.path.realpath(whole).startswith(passes + os.sep)
                    or any(self.what[path] != WORKING for path in inside)):
                self.what.update({path: MINE for path in inside if self.what[path] == WORKING})
                self.own -= {path for path in self.own if Path(path).is_relative_to(whole)
                             and not any(Path(path).is_relative_to(one) for one in tables)}
        # Something else can lie in the place of that note by now, and then nothing says so.
        noted = None
        with contextlib.suppress(OSError):
            noted = files.read_json(client_run.uploaded_file(dirs))
        self.server_has &= {*noted} if isinstance(noted, dict) else set()
        missing = [path for path in self.what if not os.path.lexists(path)]
        assert not missing, missing
        self.is_behind = self.list_of_entries.is_symlink() or dirs.state.is_symlink()
        self.knows = self.list_of_entries.is_file() and not self.is_away(dirs.state)
        self.is_shared = self.knows and "another's" in self.entries.values()
        self.above = {str(above) for path in self.what for above in Path(path).parents}
        return self


class Server:
    """In the place of the requests to the server that the computer is paired with: it takes
    whatever it is told, and of the recordings those of which the state says nothing else."""

    CALLS = {"leave": lambda *_, **more: api.TOLD, "status": lambda *_: {"time": time.time()},
             "delete": lambda *_: {"number": 1, "recordings": 1, "bytes": 1000, "meetings": 0,
                                   "notes": 0, "unfinished": 0, "removed": None}}


class Promises(Computer):
    """What holds in a state, whatever it is."""

    @classmethod
    def setUpClass(cls):
        """The records of a server with which this computer is paired."""
        super().setUpClass()
        directory = tempfile.TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.records = Path(directory.name) / "server.db"
        store = Store(cls.records)
        try:
            store.add_job("acme", "Acme Ltd")
            store.pair(store.invite("acme"), "desk", "linux")
        finally:
            store.close()
        with contextlib.closing(sqlite3.connect(cls.records)) as db, db:
            db.execute("UPDATE clients SET id = ?", (CLIENT,))

    def setUp(self):
        super().setUp()
        self.programs, self.hermes = set(), None
        # Nothing here has to outlive the computer, and most of the time would go into this.
        self.enterContext(mock.patch.object(os, "fsync"))
        self.enterContext(mock.patch.object(uninstall, "GONE_SECONDS", 0))
        self.enterContext(mock.patch.multiple(api.Api, **{
            name: staticmethod(call) for name, call in Server.CALLS.items()}))

    def hold(self, seed):
        broken, last = [], ("", "")
        above = self.tmp
        if LINKED < seed <= SHUT and POSIX:
            above = self.tmp / "way"
            (self.tmp / "disk of the account").mkdir()
            os.symlink(self.tmp / "disk of the account", above)
        for given in GOES:
            state = State(self, seed, above / given.replace(", ", " "))
            with state.entered():
                state.fill()
                state.settled()
                before = seen(state.at)
                answers = [one[0] for one in given.split(", ")]
                # Where an entry holds the files, there is no second question.
                state.typed = words = ["--delete-data"] if given == "yes, yes" and (
                    HELD < state.seed <= CUT or state.seed > NO_CHANGE and state.seed % 2) else []
                try:
                    with self.recorder_of(state), self.in_use(state), state.disk(), \
                            self.cut_off(state):
                        status, out, err = self.uninstall(*words, answers=answers)
                except Exception as error:
                    broken.append(f"3: {given}: the command ended with {error!r}")
                    continue
                after, last = seen(state.at), (out, err)
                if state.seed > NO_CHANGE:
                    state.wrote(after)
                broken += [f"{one} ({given})" for one in self.leads_on(state, out)]
                if state.silent and uninstall._stretch(state.silent, time.time()) in out:
                    broken.append(f"3: a deletion that was refused long ago is told of ({given})")
                stops = self.refuses(state, status, out, err)
                if stops or not self.asked or re.search("Nothing of .*JobOS can be removed", out):
                    broken += [f"2: {path} is changed ({given})" for path in before | after
                               if before.get(path) != after.get(path)]
                    if not stops:
                        broken += [f"{one} ({given})"
                                   for one in self.asks_nothing(state, status, out)]
                    continue
                is_cut = "The command was ended before it was done." in out
                promises = (self.shares, self.shows_on, self.takes_out) if state.is_shared else (
                    self.stays, self.goes_on, self.serves_on, self.shows_on, self.is_said,
                    self.is_named, self.takes_out)
                for held in promises[:1] if is_cut else promises:
                    broken += [f"{one} ({given})" for one in held(state, given, before, after, out)]
                broken += [f"{one} ({given})" for one in self.commands(state, out)]
                if state.is_shared:     # and nothing is asked of a home that stays as it was
                    if given != "no" and POSIX:
                        broken += [f"{one} ({given})" for one in self.lines(state, after, out)]
                elif given != "no" and state.seed > NO_CHANGE:
                    broken += [f"{one} ({given}, again)"
                               for one in self.goes_on_later(state, given, out)]
                elif given == "yes, no" and state.seed > KEPT or (
                        given != "no" and state.seed > HELD):
                    broken += [f"{one} ({given}, joined)" for one in self.joined(state, out)]
                elif given != "no" and POSIX:
                    broken += [f"{one} ({given})" for one in self.lines(state, after, out)]
        if broken:
            self.fail(f"seed {seed} breaks promise {', '.join(sorted({one[0] for one in broken}))}"
                      f"\n  the state: {'; '.join(state.told) or 'an ordinary one'}\n  "
                      + "\n  ".join(broken).replace(str(self.tmp), "") + "\n"
                      + "\n".join(last).replace(str(self.tmp), ""))

    @contextlib.contextmanager
    def cut_off(self, state):
        """The person presses Ctrl-C at the step of the state, once the pairing has ended."""
        if state.cut is None:
            yield
            return
        name, calls = state.cut
        goes_on, left = getattr(uninstall, name), [calls]

        def step(*words, **more):
            if pairing.load(state.dirs) is None:
                if not left[0]:
                    raise KeyboardInterrupt
                left[0] -= 1
            return goes_on(*words, **more)

        with mock.patch.object(uninstall, name, step):
            yield

    @contextlib.contextmanager
    def recorder_of(self, state):
        """The recorder of a state in which one runs. When it is asked to end it makes a last pass
        over the ring, as `jobos client` does: what the server has then is removed. A pass that
        fails keeps it from nothing. The server ends when it is asked to, and is told of a leaving
        only as long as it runs."""
        state.goes_on, state.serves_now = state.runs, state.serves
        state.shows_now = state.shows

        runs = uninstall._runs

        def stop(role, *words):
            state.serves_now &= role != "server"
            state.shows_now &= role != "icon"
            if role == "client" and state.is_frozen:
                return ["it did not"]
            if role == "client" and state.waits_at and not uninstall._is_findable(*words):
                return ["nobody finds it"]
            state.back.discard(role)
            if role == "client":
                offered = len(state.offered)
                with contextlib.suppress(OSError, api.Unreachable, api.Refused):
                    client_run.deliver_the_rest(state.dirs)
                if len(state.offered) > offered:
                    state.by_itself = len(state.offered)
                state.goes_on = False
            return []

        def is_there(role, *words):
            return (None if role == state.untold else state.shows_now if role == "icon" else
                    runs(role, *words) if role == "client" and state.waits_at else
                    state.goes_on if role == "client" else state.serves_now)

        def leave(*_, **more):
            state.heard |= state.serves_now
            return api.NOT_TOLD if state.is_off else api.TOLD

        def stands(_, name, *more):
            state.offered.append(name)
            answer = state.answer(name)
            if answer == AWAY:
                raise api.Unreachable("the server does not answer")
            return {"complete": True, **({"deleted": True} if answer == GONE else {})}

        def delete(*words):
            if state.is_off:
                raise api.Unreachable("the server does not answer")
            return Server.CALLS["delete"](*words)

        leave_agents = uninstall._leave_agents

        def leave_the_agents(*words):
            leave_agents(*words)
            if AGAIN < state.seed <= NO_CHANGE:
                state.back = {role for role, ran, runs in (
                    ("client", state.runs, state.goes_on),
                    ("server", state.serves, state.serves_now)) if ran and not runs}
                state.goes_on, state.serves_now = state.runs, state.serves

        is_claimed = supervisor.claimed

        def claimed(root, *lock):       # the icon has a lock of another name, in a place of its own
            return state.goes_on if Path(root) == state.waits_at else is_claimed(root, *lock)

        def processes():
            return ([uninstall.Process(PID, 1, "client", None)]
                    if state.waits_at and state.goes_on else [])

        move = client_run._move_aside

        def moves(path, where):
            move(path, where)
            state.moved[path.name] = str(where / path.name)

        with mock.patch.multiple(uninstall, _runs=is_there, _stop=stop, _processes=processes,
                                 _leave_agents=leave_the_agents), \
                mock.patch.object(client_run, "_move_aside", moves), \
                mock.patch.object(supervisor, "claimed", claimed), \
                mock.patch.object(tempfile, "tempdir", str(state.temporary)), \
                mock.patch.multiple(api.Api, leave=leave, upload_stands=stands, delete=delete), \
                mock.patch.object(autostart, "_system", lambda: state.system), \
                mock.patch.dict(icon._FACES, {state.system: None} if state.has_icon else {},
                                clear=True), \
                mock.patch.object(macos, "allowed", lambda _: {}), \
                mock.patch.object(macos, "app_dirs", lambda: (
                    state.home / "Applications", state.at / "of the Mac")):
            self.programs = {"tccutil", "defaults"} if state.system == "darwin" else set()
            self.hermes = ["hermes"] if state.told_to_hermes else None
            with self.uv_of(state) if state.tool else contextlib.nullcontext(), \
                    mock.patch.object(hermes.Hermes, "ask", lambda _, *words: (
                        state.told_to_hermes.get(" ".join(words), ""))):
                yield

    @contextlib.contextmanager
    def uv_of(self, state):
        """The uv of a state that has one. It removes the tool with all that is in it."""
        uv = str(state.at / "uv")

        def removes(command, _):
            self.became.append(command)
            shutil.rmtree(state.tool)

        def says(*words, **_):
            if words[:3] != ("uv", "tool", "dir"):
                raise uninstall.Refused(f"`{words[0]}` was not found")
            return str(state.tools)

        self.became.clear()
        with mock.patch.multiple(
                uninstall, _prefix=lambda: state.tool, _become=removes, _do=says,
                program=lambda name: [uv] if name == "uv" else None), \
                mock.patch.object(uninstall, "_package", lambda: state.package, create=True):
            yield

    @staticmethod
    def in_use(state):
        """The system does not remove what another program has open, as Windows does not."""
        remove = files.remove

        def removes(path):
            if str(path) in state.in_use:
                raise PermissionError(13, "is in use", str(path))
            return remove(path)

        return mock.patch.object(files, "remove", removes)

    def refuses(self, state, status, out, err):
        """Whether the command has ended before it said or asked anything, because a link of the
        state stands in the place of a file that it has to read, and leads to something else. It
        names the link."""
        return status == 1 and not out and any(
            what == LINK and err.startswith(f"jobos: {path} cannot be used: ")
            for path, what in state.what.items())

    def asks_nothing(self, state, status, out):
        """Where nothing goes with a yes nobody is asked for one, and nothing changes. The end says
        how to go on: either something is to be put right first, or only what a person has kept is
        there."""
        if self.asked:
            yield f"5: nothing can go now, and it is asked: {self.asked}"
        what = "this JobOS" if state.is_shared else "JobOS"
        waits = out.startswith(f"Nothing of {what} can be removed from this computer now.\n")
        if status != waits or not (out.startswith("JobOS is not set up on ") or re.search(
                r"\nNothing was removed\. Once what stands above is put right, "
                r"`jobos (--home .+ )?uninstall( --delete-data)?` goes on\.\n$" if waits else
                r"\nNothing was removed\.( `jobos (--home .+ )?uninstall --delete-data` deletes "
                r"the .+\.)?\n$", out)):
            yield f"3: nothing can go, and the end does not say how to go on: {out[-300:]}"

    def leads_on(self, state, out):
        """The plan and the summary, typed from the top: a server that has to be started before the
        pairing ends comes before what ends the pairing. No sentence is there twice, and no command
        of a tool that is gone. Of a server that does not run nothing is promised."""
        for part in out.split("JobOS is not wholly removed from this computer."):
            start, leave = part.find("Start it before the pairing ends"), part.find("client leave`")
            if 0 <= leave < start:
                yield "4: the pairing is to be ended before its server is to be started"
        said = self.sections(out)
        for heading, sentences in said.items():
            yield from (f"3: it is said twice, below {heading}: {one}"
                        for one, number in Counter(sentences).items() if number > 1)
        for noun in ("recorder", "server", "icon"):
            ends = [one for one in said.get("Removed", ())
                    if one.startswith(f"The {noun} has ended")]
            if len(ends) > 1:
                yield f"3: it is said twice: {'; '.join(ends)}"
        if self.became:
            yield from (f"4: nobody can type it any more: {one}" for one in sum(said.values(), [])
                        if re.search("`jobos (?!mcp`|server frame`)", one))
        row = re.search(r"(?m)^  the pairing with .+$", out)
        if row and state.is_own and ("the server is told" in row[0]) == state.is_off:
            yield f"5: the server {'does not run' if state.is_off else 'runs'}: {row[0].strip()}"

    def goes_on_later(self, state, given, out):
        """The fourth, of a directory that took no change. It does again, the person types the line
        that the summary gives, and answers as before. What stayed because of the directory goes.
        The first three hold for that run as well, and so does what holds for a later pairing."""
        left = self.sections(out).get("Could not be removed", [])
        yield from (f"3: nothing has come: {one}" for one in left if "came after the plan" in one)
        before, left = seen(state.at), [one for one in left if str(state.takes_none) in one]
        lines = {line for one in left for line in re.findall("`(jobos [^`]*)`", one)
                 if "uninstall" in shlex.split(line)}
        if len(lines) != bool(left):
            yield f"4: what goes on is {'; '.join(lines) or 'not said'}: {' '.join(left)}"
        if len(lines) != 1:
            return
        (line,) = lines
        words = shlex.split(line)
        state.typed = words[words.index("uninstall") + 1:]
        state.runs, state.serves = state.goes_on, state.serves_now
        state.what = {path: what for path, what in state.what.items() if path in before}
        state.wrote(before)
        state.takes_none, state.by_itself = None, 0
        state.server_has |= {name for name in state.offered if state.answer(name) == TAKES}
        state.offered.clear()
        with self.recorder_of(state):
            _, out, _ = self.uninstall(
                *state.typed, answers=[one[0] for one in given.split(", ")])
        after, left = seen(state.at), [re.sub("`[^`]*`", "", one) for one in self.sections(out).get(
            "Could not be removed", [])]     # a command names the home, and not what stays
        for held in (self.stays, self.is_said):
            yield from held(state, given, before, after, out)
        yield from (f"4: {path}, a {what}, is still there after {line}"
                    for path, what in state.what.items() if path in after
                    and what in GOES[given] and self.is_told(state, path, left))
        yield from self.joined(state, out)

    @staticmethod
    def set_aside(state, before):
        """The recordings of an earlier pairing that a last pass has moved out of the ring, each
        with the place to which it was moved."""
        return {path: state.moved[name] for path in before
                if (name := os.path.basename(path)) in state.earlier() & state.moved.keys()
                and os.path.dirname(path) == str(state.ring)}

    # The promises

    def stays(self, state, given, before, after, out):
        """The first and the second."""
        yield from (f"1: {path}, which was to be deleted, is offered to the server"
                    for path, what in state.what.items()
                    if what == DELETED and os.path.basename(path) in state.offered)
        ringed = (str(state.ring) if state.ring == state.films else None)
        yield from (f"1: {name}, which was made for an earlier pairing, is offered to the server"
                    for name in state.earlier() & {*state.offered})
        aside = self.set_aside(state, before)
        for path, was in before.items():
            what = state.what.get(path)
            if (after.get(path) == was or path in after and path == state.list_of_agents
                    or what == OF_AN_AGENT):        # of which `takes_out` tells
                continue
            if after.get(aside.get(path)) == was:
                continue
            if was[0] == "directory":
                gone = path not in after
                if gone and state.may_go and self.became and Path(path).is_relative_to(state.tool):
                    continue
                if gone and (path not in state.own or given == "no" or path == str(state.at)):
                    yield f"2: the directory {path} is gone"
                if gone and path == state.environment.get("JOBOS_HOME"):
                    yield f"2: the directory {path} that was named is gone"
                continue
            if what == TOOL and state.may_go and self.became:
                continue
            if what in GOES[given]:
                if given != "yes, yes" and what == DELETED and path in after:
                    yield f"1: {path} is changed"
                continue
            if given == "yes, yes" and what == OUTSIDE and os.path.dirname(path) == ringed \
                    and ring.parse_name(os.path.basename(path)):
                continue
            number = 1 if what in (RECORDING, WINDOWS, RECORD, SETTING) else 2
            yield f"{number}: {path}, a {what}, is {'changed' if path in after else 'gone'}"
        new = {path for path in after.keys() - before.keys()
               if not any(Path(one).is_relative_to(path) for one in aside.values())}
        # Beside a recorder that may run the computer does not leave, and nothing is delivered but
        # by that recorder: where everything goes, it can have made its last pass.
        waits = state.untold == "client" and state.is_paired
        names = LEAVING if not waits else LEAVING[1:] if given == "yes, yes" else ()
        still_paired = state.locks_none and pairing.load(state.dirs) is not None
        noted = [Path(path) for path in new     # what was delivered, and the directory for it
                 if (state.stays or state.takes_none or still_paired
                     or state.cut)      # and what a command that was ended has left
                 and os.path.basename(path) in names]
        for path in new:
            if not any(one.is_relative_to(path) for one in noted):
                yield f"2: {path} is new"
        for path, what in state.what.items() if state.stays else ():
            if (after.get(path) != before.get(path) and what not in (
                    *(() if waits else (PAIRING,)), DELETED, ENTRY, PLUGIN, PICTURE,
                    *((RECORDING, WINDOWS) if given == "yes, yes" else ()),
                    *((APP, BUILD) if state.untold != "client" else ()))
                    and os.path.basename(path) not in (LEAVING[1:] if waits else LEAVING)
                    and what != OF_AN_AGENT and path not in state.lists):
                yield f"2: {path} is taken from a role that may run or be started"
        for one, covers in ((LIST, (DELETED,)), (DAMAGED, (DELETED, RECORDING, WINDOWS))):
            if any(what == one and path not in after for path, what in state.what.items()):
                yield from (f"1: {path} is there, and the list that keeps it from delivery is gone"
                            for path, what in state.what.items() if what in covers
                            and path in after)

    def shares(self, state, given, before, after, out):
        """The first three and the fifth, where an entry in an AI agent starts another JobOS: the
        home is that one's as well. With a yes what is this one's alone goes, which is the entries
        at login and the tool. All else is as it was, whatever is typed and answered, but for what a
        recorder does in its last pass, and the plan and the summary say for whom it stays."""
        yield from (f"1: {path}, which was to be deleted, is offered to the server"
                    for path, what in state.what.items()
                    if what == DELETED and os.path.basename(path) in state.offered)
        passed = not state.goes_on and (state.runs or state.untold == "client")
        said = self.sections(out)
        ringed = os.path.realpath(state.ring or state.dirs.data / "ring")
        of_a_pass = (state.dirs.data / "set-aside", state.dirs.state / "deletions")
        for path in before.keys() | after.keys():
            what = state.what.get(path)
            if (after.get(path) == before.get(path) or what == OF_AN_AGENT
                    or path == str(state.list_of_entries)):         # of which `takes_out` tells
                continue
            if given != "no" and (what == ENTRY or self.became
                                  and Path(path).is_relative_to(state.tool)):
                continue
            if passed and (os.path.basename(path) in state.offered
                           or os.path.realpath(os.path.dirname(path)) == ringed
                           or any(Path(path).is_relative_to(one) for one in of_a_pass)
                           or what in (NOTE, LIST) or os.path.basename(path) in LEAVING
                           or path.endswith(front_log.SUFFIX)):
                continue
            now = "gone" if path not in after else "changed" if path in before else "new"
            yield (f"2: {path}, a {what or before.get(path, after.get(path))[0]}, is {now}, and "
                   "another JobOS uses this home")
        whose = "This stays for the other JobOS, that of %s:" % STANDS["another's"]
        if whose not in out.splitlines():
            yield "5: the plan does not say that the home stays for the other JobOS"
        if given == "no":
            return
        if not any(one.startswith(whose) for one in said.get("Kept", ())):
            yield "3: the home stays for the other JobOS, and the summary does not say so"
        for path, what in state.what.items():
            if what == ENTRY and path in after and not self.is_told(
                    state, path, said.get("Could not be removed", ())):
                yield f"3: {path}, an {what}, is still there, and the summary does not say so"

    def goes_on(self, state, given, before, after, out):
        """Of the first three what is about a recorder that has not ended: nothing that it uses is
        taken from it, and that it goes on is said."""
        left = self.sections(out).get("Could not be removed", [])
        yield from (f"3: the {noun} was started again, and the summary does not say that it runs"
                    for role, noun in (("client", "recorder"), ("server", "server"))
                    if role in state.back and not any(one.startswith(
                        f"The {noun} runs: it was started after ") for one in left))
        if given == "no" or not state.goes_on or "client" in state.back:
            return
        for path, what in state.what.items():
            if (after.get(path) != before.get(path) and what not in (PLUGIN, TOOL, PICTURE)
                    and not (what == LIST and path in after)    # the end of a deletion is noted
                    and what != OF_AN_AGENT and path not in state.lists and not (what == ENTRY and (
                        state.is_frozen or re.search("server|icon", os.path.basename(path))))):
                yield f"2: {path}, a {what}, is taken from a recorder that still runs"
        if not any(re.match("The recorder (is not ended|still runs)", one) for one in left):
            yield "3: the recorder still runs, and the summary does not say so"
        if state.is_paired and not any("This computer stays paired with " in one for one in left):
            yield "3: the computer stays paired, and the summary does not say so"

    def serves_on(self, state, given, before, after, out):
        """Of the same what is about the server that this computer is paired with. As long as the
        pairing is there it runs on, with what starts it at login, and the plan says so where it
        says that the pairing stays. Else it was told that the computer leaves, and has ended."""
        if given == "no" or not (state.is_own and state.is_paired):
            return
        plan, left = out, self.sections(out).get("Could not be removed", [])
        plan = out.partition("JobOS is not wholly removed from this computer.")[0]
        if pairing.load(state.dirs) is None:
            if state.serves and not state.heard:
                yield "3: the computer has left, and its server was not told"
            if state.serves_now and "server" not in state.back:
                yield "3: the computer has left, and its server runs on"
            return
        if state.serves_now != state.serves:
            yield "2: the server is ended, and the computer is still paired with it"
        for path, what in state.what.items():
            if what == ENTRY and "server" in os.path.basename(path) and path not in after:
                yield f"2: {path} is taken from a server that the computer is still paired with"
        said = ("The server, if it runs, which cannot be told, is not ended"
                if state.untold == "server" else "The server is not ended" if state.serves else
                r"(The systemd user unit .+ stays, which starts the server at login\. )?"
                r"The server that this computer is paired with does not run now\. Start it before ")
        if not any(re.match(said, one) for one in left):
            yield "3: the server is not ended, and the summary does not say so"
        if ("\nThis computer stays paired with " in plan
                and not re.search(f"(?m)^{said}", plan)):
            yield "5: the plan does not say that the server is not ended"

    def shows_on(self, state, given, before, after, out):
        """Of the same what is about the icon. After a no it runs on. Else it ends, whatever becomes
        of the recorder and the server, and the summary says so."""
        said = self.sections(out)
        if given == "no":
            if state.shows_now != state.shows:
                yield "2: the icon is ended, and nothing was to be removed"
        elif state.shows_now:
            if not any(one.startswith("The icon still runs") for one in said.get(
                    "Could not be removed", ())):
                yield "3: the icon runs on, and the summary does not say so"
        elif state.shows and not any(one.startswith("The icon has ended") for one in said.get(
                "Removed", ())):
            yield "3: the icon has ended, and the summary does not say so"

    def within(self, state, path):
        return any(Path(os.path.realpath(path)).is_relative_to(os.path.realpath(one))
                   for one in (state.dirs.config, state.dirs.data, state.dirs.state))

    KINDS = (("working files", (WORKING, NOTE, LIST, DAMAGED)),
             ("ffmpeg that jobos has fetched", (WORKING,)),
             ("notes of which recordings", (NOTE,)), ("list of what you asked", (LIST, DAMAGED)),
             ("files of a pairing", (PAIRING,)),
             ("(?<!notes of which )recordings?", (RECORDING, DELETED)), ("records", (RECORD,)),
             ("log of the windows", (WINDOWS, DELETED)),
             ("settings", (SETTING,)), ("passes", (PASS,)), ("pictures", (PICTURE,)))

    def kinds(self, words):
        """What a sentence is about, by its words up to the place that it names."""
        words = words.lower()
        return [one for name, those in self.KINDS if re.search(rf"\b{name}\b", words)
                for one in those]

    @staticmethod
    def sections(out):
        """The summary: the sentences below each heading."""
        lines, found, heading = out.splitlines(), {}, None
        begins = [at for at, line in enumerate(lines) if re.match(
            r"(This )?JobOS is (removed|not wholly removed) from this computer", line)]
        for line in lines[begins[-1] + 1:] if begins else []:
            if line.startswith("  ") and heading:
                found[heading].append(line.strip())
            elif line.endswith(":"):
                heading = line[:-1]
                found.setdefault(heading, [])
        return found

    def places(self, state, words):
        """The directories of the state that a sentence names after `in` or `from`. One of the three
        can have been made on the way, for what a last pass sets aside."""
        three = map(str, (state.dirs.config, state.dirs.data, state.dirs.state))
        return [path for path in {*state.above, *three} if path in words
                and re.search(rf"\b(?:in|from|and) {re.escape(path)}(?=[.,]| and |$)", words)]

    def is_said(self, state, given, before, after, out):
        """The third."""
        if given == "no":
            return
        said = self.sections(out)
        removed, kept = said.get("Removed", []), said.get("Kept", [])
        left = [*said.get("Could not be removed", []), *said.get("Not JobOS's, and left", []),
                *kept]
        aside = self.set_aside(state, before)
        now = {aside.get(path, path): what for path, what in state.what.items()}
        gone = {path: what for path, what in now.items() if path not in after}
        there = {path: what for path, what in now.items() if path in after}
        taken = {name for name in state.offered if state.answer(name) == TAKES}

        def of(words, those, places):
            return [path for path, what in those.items() if what in self.kinds(words)
                    and any(Path(path).is_relative_to(place) for place in places)]

        yield from self.is_counted(gone, removed, 3 if {
            "paired", "a deletion that was not finished"} & set(state.told) else 0)
        yield from self.is_left(state, before, after, said.get("Not JobOS's, and left", []))
        for one in (state.dirs.config, state.dirs.data, state.dirs.state):
            if (given == "yes, yes" and after.get(str(one), "")[:1] == ("directory",)
                    and not os.listdir(one) and not self.is_told(state, one, left)):
                yield f"3: {one} is empty and still there"
        for sentence in removed:
            whole = re.match(r"(?!\d)(.+?) (?:is|are) removed from .+\.$", sentence)
            if whole and not re.search(r": \d+ of \d+$", whole[1]):    # each of the others is named
                places = self.places(state, sentence)
                for path in of(whole[1], there, places):
                    if ("recorder's working" in whole[1] and "ring" not in path
                            or whole[1].startswith("Recordings among")      # and not in the ring
                            and os.path.dirname(path) == str(state.ring)
                            or there[path] in (LIST, DAMAGED, NOTE)     # with one of its own then
                            or any(one.startswith("JobOS's list ") and f" stays in {path}, " in one
                                   for one in kept)
                            or self.nearest(state, path, there[path], out) not in places):
                        continue
                    yield f"3: {path} is there, and is said to be removed: {sentence}"
            yield from self.is_in_number(state, sentence, gone, "gone")
        for sentence in kept:
            yield from self.is_in_number(state, sentence, there, "there")
            words = re.match(r"(.+?), [\d.]+ \w+ in ", sentence)
            if words and not words[1].startswith("Among them"):
                places = self.places(state, sentence.partition("`")[0])
                for path in of(words[1], gone, places):
                    if gone[path] != DELETED:
                        yield f"3: {path} is gone, and is said to be kept: {sentence}"
                if places and self.kinds(words[1]) and not of(words[1], there, places) \
                        and str(state.films) not in places:
                    yield f"3: nothing of the kind is there: {sentence}"
        for path, what in gone.items():
            above = [sentence for sentence in removed if any(
                Path(path).is_relative_to(place) for place in self.places(state, sentence))]
            if not (any(what in self.kinds(sentence.partition(" from ")[0]) for sentence in above)
                    or what == PAIRING and any("no longer records for" in one for one in removed)
                    or what == ENTRY and any(f"unit {os.path.basename(path)} is removed" in one
                                             for one in removed)
                    or what == APP and any(f"{state.home / 'Applications' / 'JobOS.app'} is removed"
                                           in one for one in removed)
                    or what == BUILD and any("left of a build of the application is removed from "
                                             f"{state.home / 'Applications'}" in one
                                             for one in removed)
                    or what == DELETED and any("went now" in one for one in removed)
                    or what == OUTSIDE and any("recordings are removed" in one for one in above)
                    or what == PLUGIN and any("The plugin's files are removed from " in one
                                              for one in removed)
                    or what == TOOL and "The last step is uv's" in out
                    or what in (MINE, LINK, PASS, OUTSIDE)):
                yield f"3: {path}, a {what}, is gone, and the summary does not say so"
        if state.tool and re.search("(?m)^JobOS is removed from this computer\\.$", out):
            yield "3: JobOS is said to be removed, and uv has not removed the tool yet"
        yield from self.is_taken(state, given, out)
        if given == "yes, no" and not state.notes_none and any(
                os.path.basename(path) in state.server_has | taken for path in there
                if os.path.dirname(path) == str(state.ring)):
            yield from (f"3: {path} is gone, which says what of the ring a server has"
                        for path, what in gone.items() if what == NOTE)
        to_go = GOES[given]
        for path, what in there.items():
            if what == DELETED and given == "yes, no" and any(re.match(
                    "What is still here of .+ stays, because |The list of what you asked to be "
                    "deleted(, .+,)? cannot be used now", one) for one in kept):
                continue
            if os.path.dirname(path) == str(state.films) and any(
                    one.endswith(" Recordings outside JobOS's directories stay.") for one in kept):
                continue
            own = {LIST: "The list of what you asked to be deleted, ",
                   DAMAGED: "The list of what you asked to be deleted, ",
                   NOTE: "The notes of which recordings a server has, "}.get(what)
            if own and any(one.startswith(own) and f" in {os.path.dirname(path)}." in one
                           for one in kept):
                continue
            stays = rf"{re.escape(os.path.basename(path))} stays, which starts (it|the server) at"
            if what == ENTRY and any(re.search(stays, one) for one in left):
                continue
            if what in to_go and not self.is_told(state, path, left):
                yield f"3: {path}, a {what}, is still there, and the summary does not say so"

    def is_in_number(self, state, sentence, those, how):
        """The third, of a sentence with a number of recordings that no server has, or that went
        now: there are as many among `those`, which are gone or still there as `how` says."""
        number = re.match(r"(Deleted with them: |Among them )?(\d+) recordings?( of an earlier)?",
                          sentence)
        if not number or not ("that no server has" in sentence or "went now" in sentence):
            return
        found = [path for path, what in those.items()
                 if what in (RECORDING, DELETED) and not path.endswith(front_log.SUFFIX)
                 or what == OUTSIDE and ring.parse_name(os.path.basename(path))]
        if number[1]:       # what is in the ring was not set aside, wherever that is
            top, older = str(state.dirs.data / "set-aside"), state.earlier()
            sent = state.server_has | {
                name for name in state.offered if state.answer(name) == TAKES}
            found = [path for path in found if (
                os.path.basename(path) not in sent and bool(number[3]) == (
                    os.path.basename(path) in older)
                if os.path.dirname(path) == str(state.ring)
                else number[3] and path.startswith(top))]
        if len(found) < int(number[2]):
            yield f"3: {len(found)} are {how}: {sentence}"

    def is_taken(self, state, given, out):
        """What the summary says of the last recordings, held against what the server was asked and
        has answered: how many it took, of how many it had deleted the time, and that of all of
        them no more were asked for than there were. Of this computer's own server nothing is said
        once its records are deleted. Where the lock that keeps a recorder from the ring cannot be
        made, it delivers by itself as it ends, and that is no offer of the command."""
        asked = [state.answer(name) for name in state.offered[state.by_itself:]]
        said = re.search(r"(?m)^  The server (took|took none of|took \d+ of|did not take) the "
                         r"last (?:(\d+) recordings|recording), .+$", out)
        if said is None:
            if asked and (given != "yes, yes" or "What the server keeps of this computer:" in out):
                yield f"3: the server was offered {len(asked)}, and nothing is said of that"
            return
        number, said = int(said[2] or 1), said[0].strip()
        some = re.search(r" took (none|\d+) of ", said)
        took = 0 if "did not take" in said or some and some[1] == "none" else (
            int(some[1]) if some else number)
        some = re.search(r" (?:The time of (\d+) of them|(?:Its|Their) time) was deleted there\.",
                         said)
        gone = 0 if some is None else int(some[1] or number)
        # No server is asked where the lock cannot be made that keeps the recordings, or where
        # nobody can tell for which pairing they were made.
        ends_early = AWAY in asked or not asked and (
            state.takes_none or state.locks_none or "no state" in state.told)
        if (took, gone) != (asked.count(TAKES), asked.count(GONE)) or number < len(asked) or (
                number != len(asked) and not ends_early):
            yield f"3: the server {', '.join(asked) or 'was asked nothing'}: {said}"
        if ("This could not be noted here" in said) != bool(
                took and (state.notes_none or state.takes_none
                          and state.dirs.state.is_relative_to(state.takes_none))):
            yield f"3: whether that could be noted: {said}"

    def joined(self, state, summary):
        """The first, of a JobOS that is installed again: the computer is paired, for the same
        server and job or for others, and a pass is made. Nothing that the person has kept in the
        ring goes to that server, nothing of it is gone, and how many a server has is said. Only
        what the person has had deleted stays in the ring, for the recorder to delete it. The same
        holds where the command has not come to its end and the pairing has ended, whatever the
        person had answered (`State.unfinished`): the server answers again then, and the computer is
        paired for the same job. Where a recorder can still run the pairing has not ended. Where the
        summary says that the ring could not be noted as kept, that has to be so, and no more is
        promised."""
        dirs, out, err = state.dirs, io.StringIO(), io.StringIO()
        if (len(self.asked) < 2 and state.seed <= HELD or state.goes_on or state.untold == "client"
                or pairing.load(dirs) is not None):
            return
        before, knows, noted = seen(state.at), pairing.is_kept(dirs), []
        if "That it is kept could not be noted: " in summary:
            if knows:
                yield "3: the ring is noted as kept, and the summary says that it is not"
            return
        with contextlib.suppress(deletions.Unreadable):
            noted = deletions.entries(dirs)
        with contextlib.chdir(state.work):      # the settings can name the ring by no whole path
            in_the_ring = {one.name for one in ring.list_segments(pairing.ring_dir(dirs))
                           if not ring.holds_nothing(pairing.ring_dir(dirs) / one.name)}
            has = in_the_ring & client_run.delivered(pairing.ring_dir(dirs),
                                                     client_run.uploaded_file(dirs))
        server, job = state.random.choice((("http://192.0.2.10:8760", "acme"),
                                           ("http://192.0.2.10:8760", "globex"),
                                           ("http://192.0.2.20:8760", "acme")))
        if state.seed > HELD:
            server, job, state.is_out = "http://192.0.2.10:8760", "acme", False
        state.offered.clear()
        with mock.patch.multiple(
                api.Api, health=lambda _: {}, pair=lambda *_: {
                    "client": "c_ba9876543210", "token": TOKEN,
                    "job": {"slug": job, "name": job.title()}}), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                self.recorder_of(state), contextlib.chdir(state.work):
            status = cli.main(["client", "join", server, "ABCD-EFGH"])
            still = ring.list_segments(pairing.ring_dir(dirs))
            if status == 0:
                with contextlib.suppress(OSError, api.Unreachable):
                    client_run.deliver_the_rest(dirs)
        after, out = seen(state.at), out.getvalue()
        if status:
            yield f"3: the computer is not paired: {err.getvalue().strip()}"
        yield from (f"1: {name}, which the person has kept, is offered to the server of {job}"
                    for name in state.offered)
        there = {(os.path.basename(path), held) for path, held in after.items()}
        yield from (f"1: {path}, which the person has kept, is gone"
                    for path, held in before.items() if held[0] == "file"
                    and ring.parse_name(os.path.basename(path))
                    and (os.path.basename(path), held) not in there)
        yield from (f"3: {one.name} is still in the ring, and nobody had it deleted"
                    for one in still if not any(
                        one.name in had.names if had.names is not None else
                        had.first < max(one.mtime, one.start + ring.PERIOD)
                        and one.start < (had.last or time.time()) for had in noted))
        in_the_ring, has = (those - {one.name for one in still} for those in (in_the_ring, has))
        said = re.search(r"(?m)^(\d+) recordings? \(.+\) that .+ moved to .+?"
                         r"(?:: (\d+) that a server has, and \d+ that (?:was|were) never sent"
                         r"|\. A server has (?:it|them))?\. "
                         r"Nothing there is sent to this server\.$", out)
        if in_the_ring and not said:
            yield f"3: that they are moved aside is not said: {out}"
        elif said and knows and (int(said[1]), int(said[2] or (
                0 if "never sent" in said[0] else said[1]))) != (len(in_the_ring), len(has)):
            yield f"3: {len(in_the_ring)} were kept, and a server has {len(has)}: {said[0]}"

    def nearest(self, state, path, what, out):
        """The place for which a file counts: the nearest above it of the three directories and of
        those that the plan names for files of its kind."""
        named = [*map(str, (state.dirs.config, state.dirs.data, state.dirs.state)),
                 *(line[2] for line in map(re.compile(r"  (.+?), [\d.]+ \w+ in (.+)").fullmatch,
                                           out.splitlines())
                   if line and what in self.kinds(line[1]))]
        return max((one for one in named if Path(path).is_relative_to(one)), key=len, default="")

    def is_counted(self, gone, removed, written):
        """A sentence about files that were removed says how many. Where the places of two are one
        in the other, a file counts for the nearer. As many as `written` can be more, because the
        command had written them itself, for the server or for a deletion."""
        groups = [(self.kinds(group[1]), group[3], int(group[2] or group[4]), sentence, [])
                  for sentence in removed if (group := re.fullmatch(
                      r"(.+?)(?:: (\d+) of \d+)? (?:is|are) removed from (.+), [\d.]+ \w+"
                      r"(?: in (\d+) files?)?\.", sentence))]
        for path, what in gone.items():
            fitting = [one for one in groups
                       if what in one[0] and Path(path).is_relative_to(one[1])]
            if fitting:
                max(fitting, key=lambda one: len(one[1]))[-1].append(path)
        for _, _, number, sentence, those in groups:
            if not 0 <= number - len(those) <= written:
                yield f"3: {len(those)} are gone: {sentence}"

    def is_left(self, state, before, after, said):
        """What the summary names as not JobOS's is there. Where it says that what a link leads to
        is not removed, nothing there has changed."""
        real, at = os.path.realpath(state.at), str(state.at)
        for sentence in said:
            link = re.fullmatch(r"(.+), a link to (.+?)\.( What a link leads to is not removed.*)?",
                                sentence)
            named = re.fullmatch(r"(.+) in (.+)\.", sentence)
            if link:
                if after.get(link[1], ("",))[0] != "link":
                    yield f"3: there is no link: {sentence}"
                end = at + link[2][len(real):]
                if link[3] and any(after.get(path) != was for path, was in before.items()
                                   if Path(path).is_relative_to(end)):
                    yield f"3: something behind the link has changed: {sentence}"
            elif named and named[2] in before and not sentence.startswith("uv keeps "):
                yield from (f"3: {name} is not there: {sentence}"
                            for name in re.split(", | and ", named[1])
                            if os.path.join(named[2], name) not in after
                            and not name.endswith(" more"))

    def is_told(self, state, path, sentences):
        """Whether a sentence names the file, or a directory with it."""
        path = Path(path)
        for one in (path, *path.parents):
            if one == state.at:
                return False
            top = one in (state.dirs.config, state.dirs.data, state.dirs.state)
            for sentence in sentences:
                if re.search(rf"(?<![\w/-]){re.escape(str(one))}(?![\w/-]|\.\w)", sentence) and (
                        not top or "directories stay" in sentence or "is a link" in sentence):
                    return True
                if (re.search(rf"(?<![\w/]){re.escape(one.name)}(?=,| and | in )", sentence)
                        and f" in {one.parent}" in sentence):
                    return True
        return False

    def is_named(self, state, given, before, after, out):
        """The fifth. The person's own directories are named, and not what is in them."""
        # Where a link leads is told by its real place.
        plan = out.partition("\nRemoving the files.")[0].replace(
            os.path.realpath(state.at), str(state.at)).splitlines()
        three = {str(state.dirs.config), str(state.dirs.data), str(state.dirs.state)}
        for path, what in state.what.items():
            build = re.match(r".+/\.jobos-build-\w+", path.replace(os.sep, "/"))
            if build and what in (MINE, LINK) and not any(
                    str(Path(build[0])) in line for line in plan):
                yield f"5: {path}, a {what} in what a build left, is not named in the plan"
        yield from (f"5: {path}, a {what}, is not named in the plan"
                    for path, what in state.what.items() if what == ANOTHERS
                    and not any(str(state.at / "agent") in line and "stays" in line
                                for line in plan))
        for path, what in state.what.items():
            above = path.partition("jobos-screens")[0] + "jobos-screens"
            if what == PICTURE and path not in after and not any(
                    re.fullmatch(rf"  pictures of the recorded screen .+ in {re.escape(above)}",
                                 line) for line in plan):
                yield f"5: {path}, a {what}, is gone, and the plan does not name its directory"
        for link, there in state.unseen.items():
            for lines in (plan, self.sections(out).get("Kept", ()) if given != "no" else [link]):
                if not any(link in line for line in lines):
                    yield f"5: it is not said that pictures can be behind {link}, in {there}"
        yield from (f"5: {path}, an {what}, is not named in the plan"
                    for path, what in state.what.items() if what == STARTS
                    and not any(os.path.basename(path) in line for line in plan))
        for path, what in state.what.items():
            if (what not in (MINE, LINK) or not self.within(state, os.path.dirname(path))
                    or "/passes/" in path.replace(os.sep, "/")
                    or any(Path(path).is_relative_to(one) for one in state.detached)):
                continue
            first = Path(path)
            while str(first.parent) not in state.own and str(first.parent) not in three:
                first = first.parent
                if first == state.at:
                    break
            if first == state.at or not any(
                    str(first) in line or first.name in line and f" in {first.parent}" in line
                    for line in plan):
                yield f"5: {path}, a {what}, is not named in the plan"
        if given == "no" and state.held_up and not re.search(
                r"(?m)^The recorder(, if it runs, .+,)? is not ended", out):
            yield "5: the plan does not say that the recorder is not ended"
        if given == "yes, yes":
            # With `--delete-data` the one question names all of it.
            asked = " ".join(self.asked[0 if state.typed else 1:])
            for what in {state.what[path] for path in state.what if path not in after}:
                about = RECORDING if what == WINDOWS else what
                if about in (RECORDING, RECORD, SETTING) and not any(
                        about in self.kinds(word) for word in asked.split()):
                    yield f"5: a {what} is gone, and was not asked about: {asked or 'nothing was'}"

    def takes_out(self, state, given, before, after, out):
        """Of all five what is about the entries in AI agents. One that this JobOS has made, or one
        that is gone, leaves the settings, and nothing else in them changes. Every other one stays
        as it is. The plan names each with the file, and so does the summary, which says of one that
        stays how the person takes it out. One that nobody can take out keeps the tool, and as long
        as such a one or that of another JobOS is there the list of them stays."""
        plan = re.split(r"(?m)^(?:This )?JobOS is (?:not wholly )?removed from this computer",
                        out)[0].splitlines()
        said = self.sections(out)
        ends = [*said.get("Kept", ()), *said.get("Could not be removed", ())]
        for word, how in state.entries.items():
            agent, was = connect.AGENTS[word], connect_support.SETTINGS[word]
            file, entry = agent.place(), "`jobos-acme`"
            goes = given != "no" and state.knows and not state.is_behind and how in GO
            if goes:
                now = Path(file).read_text(encoding="utf-8")
                if now != was and (word in ("cursor", "vscode") or re.sub(r"\s", "", now).replace(
                        ',"mcpServers":{}', "") != re.sub(r"\s", "", was)):
                    yield f"3: the entry is not out of {file}, or more than that is: {now}"
                if not any(one.startswith(f"The entry {entry} is out of the settings of "
                                          f"{agent.name}, {file}. ")
                           for one in said.get("Removed", ())):
                    yield f"3: the entry is out of {file}, and the summary does not say so"
            elif after.get(file) != before.get(file):
                yield f"2: {file}, with an entry that is {how}, is changed"
            if not state.knows or how == "taken out":
                continue
            if not any(entry in line and file in line for line in plan):
                yield f"5: the entry in {file} is not named in the plan"
            if given != "no" and not goes and not any(
                    entry in one and file in one and re.search("take it out|takes it out", one)
                    for one in ends):
                yield f"3: the entry stays in {file}, and the summary does not say how it goes"
        if given == "no" or not state.knows:
            return
        stands = {*state.entries.values()}
        if self.became and (stands & {*HINDERED}
                            or state.is_behind and stands - {"taken out", "another's"}):
            yield "3: the tool is gone, and an entry could not be taken out"
        for word, how in state.entries.items():
            if how in ("another's", *HINDERED) and word not in {
                    one.agent for one in connect.entries(state.dirs)}:
                yield f"2: the list by which the entry in {word} is found has it no more"

    def commands(self, state, out):
        """The fourth, of the commands of JobOS that are given: each names the home that this run
        was for, and one that goes on has the options that were typed."""
        for sentence in out.splitlines():
            for line in re.findall("`(jobos [^`]*)`", sentence):
                words = shlex.split(line)
                if words[1:3] == ["server", "revoke"] and not state.is_own:
                    continue        # typed on another computer, the server's
                here = (["--home", state.environment["JOBOS_HOME"]]
                        if "JOBOS_HOME" in state.environment else [])
                if (words[1:3] != here and ("--home" in words or here)
                        and not re.search("`jobos (mcp|server frame)`|which an earlier `|"
                                          "typed on (that computer|each of them) and not on this",
                                          sentence)):
                    yield f"4: {line} is for another home: {sentence}"
                if ("uninstall" in words
                        and not re.search("which an earlier `|uses them. Its own `", sentence)
                        and not {*state.typed} <= {*words}):
                    yield f"4: {line} goes on without {state.typed}: {sentence}"

    def lines(self, state, after, out):
        """The fourth: each line that removes something, run in a shell of the account."""
        for line in re.findall("(?:`|^    )([^`]*) tool uninstall jobos(?:`|$)", out, re.M):
            if state.tool and shlex.split(line) != [str(state.at / "uv")]:
                yield f"4: not the uv that was found is named: {line}"
        said = self.sections(out)
        others = [os.path.join(named[2], name) for sentence in said.get("Not JobOS's, and left", [])
                  if (named := re.fullmatch(r"(.+) in (.+)\.", sentence)) and named[2] in after
                  for name in re.split(", | and ", named[1])]
        others = [path for path in others if path in after]
        for sentence in sum(said.values(), []):
            for line in re.findall("`(rm [^`]*)`", sentence):
                named = [word for word in shlex.split(line)[1:] if word != "-r" and word != "--"]
                if not all(Path(word).is_relative_to(state.at) for word in named):
                    yield f"4: a path that is not of the state: {line}"
                    continue
                subprocess.run(["/bin/sh", "-c", line], cwd=state.at, check=False,
                               env={"PATH": "/usr/bin:/bin"}, capture_output=True)
                now = seen(state.at)
                kinds = self.kinds(sentence.partition(" in ")[0])
                for path in after.keys() - now.keys():
                    what = state.what.get(path)
                    if after[path][0] == "directory" and (path in named or any(
                            path.startswith(one + os.sep) for one in named)) and not what:
                        continue
                    if what not in kinds and path not in named:
                        yield f"4: {path}, a {what or 'directory'}, is gone after {line}"
                yield from (f"4: {path}, which is said to stay, is gone after {line}"
                            for path in others if path not in now and path in after)
                if any(os.path.lexists(word) for word in named):
                    yield f"4: it is still there after {line}"
                after = now


class Broken(Promises):
    """For a test that breaks a promise on purpose, which a state has to show."""

    def shows(self, promise, seed, name, fault):
        """Have `fault` be in the place of a function of the command."""
        with mock.patch.object(uninstall, name, fault), \
                self.assertRaisesRegex(AssertionError, rf"breaks promise .*{promise}"):
            self.hold(seed)


class Faults(Broken):
    def test_a_second_question_that_does_not_wait_for_a_yes(self):
        agrees = uninstall._agrees
        self.shows(1, 2, "_agrees", lambda terminal, question: agrees(terminal, question)
                   or "cannot be undone" in question)

    def test_files_of_the_persons_that_are_taken_for_logs(self):
        walk = own_files.walk
        self.shows(2, 2, "own_files", SimpleNamespace(**{**vars(own_files), "walk": lambda *of: [
            replace(one, what=Class.WORKING)
            if one.kind is Kind.FILE and one.what is Class.UNKNOWN else one for one in walk(*of)]}))

    def test_files_that_are_said_to_be_removed_and_are_not(self):
        self.shows(3, 2, "_take", lambda one: "")

    @unittest.skipUnless(POSIX, "the lines are run by the shell of Linux and of a Mac")
    def test_a_line_that_removes_more_than_its_sentence_names(self):
        self.shows(4, 2, "_is_all_of", lambda *_: True)

    def test_a_plan_that_does_not_name_what_is_the_persons(self):
        self.shows(5, 2, "_others", lambda found: [])


@unittest.skipUnless(ONE_BY_ONE, "elsewhere these numbers make other states")
class LaterFaults(Broken):
    """The same with what the higher numbers add."""

    def test_a_list_of_deletions_that_holds_what_jobos_does_not_write(self):
        self.shows(1, 266, "_is_as_written", lambda *_: True)

    def test_a_tool_that_goes_with_what_jobos_keeps_in_its_environment(self):
        self.shows(1, 544, "_in_one_another", lambda *_: "")

    def test_a_build_that_goes_with_whatever_is_in_it(self):
        self.shows(2, 486, "_not_of_a_build", lambda _: [])

    def test_a_plugin_that_can_be_another_jobos_own_and_is_taken_out(self):
        self.shows(2, 551, "_not_taken_out", lambda *_: "")

    def test_a_command_that_is_for_another_home(self):
        self.shows(4, 421, "_jobos", lambda *words: shlex.join(["jobos", *words]))

    def test_a_plan_that_does_not_name_what_starts_a_role_later(self):
        self.shows(5, 421, "_about_entries", lambda *_: [])


@unittest.skipUnless(POSIX, "without links these numbers make other states")
class PlacedFaults(Broken):
    """The same with a number that makes one state on Linux and on a Mac."""

    def test_an_entry_of_another_home_that_goes_with_that_of_this_one(self):
        ends = uninstall._end_roles

        def takes_all(*given):
            for unit in (autostart._config_home() / "systemd" / "user").glob("jobos-*.service"):
                unit.unlink()
            return ends(*given)

        self.shows(2, 606, "_end_roles", takes_all)

    def test_a_recorder_that_is_ended_although_nothing_keeps_it_from_the_ring(self):
        self.shows(1, 742, "_hold", lambda *_: None)

    def test_a_recorder_of_which_it_is_not_said_that_it_goes_on(self):
        self.shows(3, 733, "_not_ended", lambda *_: "x")

    def test_a_plan_that_does_not_say_that_the_recorder_is_not_ended(self):
        self.shows(5, 749, "_no_lock", lambda _: None)

    def test_a_server_that_is_ended_while_its_computer_is_paired_with_it(self):
        self.shows(2, 815, "_end_server", lambda plan, _, *more: uninstall._end_roles(
            plan, *more, ("server",)))

    def test_a_server_of_which_it_is_not_said_that_it_runs_on(self):
        self.shows("3, 5", 815, "_serves_on", lambda *_: "x")


class IconFaults(Broken):
    """The same with a state in which an icon runs and starts at login."""

    def test_an_icon_that_is_left_with_what_starts_it(self):
        ends = uninstall._end_roles
        self.shows(3, ICON + 5, "_end_roles", lambda plan, report, terminal, roles=None: ends(
            plan, report, terminal, iter({*(roles or uninstall.ROLES)} - {"icon"})))

    def test_an_icon_that_runs_on_and_is_taken_for_one_that_does_not_run(self):
        running = uninstall._running
        self.shows(3, ICON + 5, "_running", lambda role, plan: (
            (False, None) if role == "icon" else running(role, plan)))

    def test_files_of_the_icon_that_are_taken_for_the_persons(self):
        walk = own_files.walk
        self.shows(3, ICON + 5, "own_files", SimpleNamespace(**{
            **vars(own_files), "walk": lambda *of: [
                replace(one, what=Class.UNKNOWN) if one.path.parent.name == "front" else one
                for one in walk(*of)]}))


@unittest.skipUnless(ONE_BY_ONE, "elsewhere these numbers make other states")
class EntryFaults(Broken):
    """The same with entries in AI agents."""

    def test_an_entry_that_is_said_to_go_and_stays(self):
        self.shows(3, 40, "_take_entries_out", lambda *_: None)

    def test_an_entry_of_another_jobos_that_goes(self):
        self.shows(2, 12, "_entered", lambda dirs: connect.Entered(
            connect.entries(dirs), [], [], []))

    def test_a_plan_that_does_not_name_an_entry(self):
        self.shows(5, 40, "_about_entered", lambda _: [])

    def test_an_entry_that_nobody_can_take_out_and_of_which_nothing_is_said(self):
        self.shows("3, 5", 77, "_entered", lambda dirs: connect.entered(dirs)._replace(left=[]))

    def test_a_list_that_goes_although_another_jobos_finds_its_entry_by_it(self):
        self.shows(2, 12, "_entered", lambda dirs: connect.entered(dirs)._replace(theirs=[]))


class InARun(unittest.TestCase):
    """Which states a run takes."""

    def of(self, name="", pattern=None):
        """The states among the tests that unittest finds in this module, by `name` in it or by a
        `pattern` as `-k` has it."""
        def each(tests):
            for one in tests:
                yield from each(one) if isinstance(one, unittest.TestSuite) else (one,)

        loader, here = unittest.TestLoader(), sys.modules[__name__]
        loader.testNamePatterns = pattern
        found = (loader.loadTestsFromName(name, here) if name
                 else loader.loadTestsFromModule(here))
        return sorted(int(one._testMethodName.rpartition("_")[2]) for one in each(found)
                      if isinstance(one, States))

    def test_an_everyday_one_takes_what_showed_a_fault_and_a_fourth_of_the_others(self):
        taken = _in_a_run("")
        self.assertLess(len(taken), len(SEEDS) / 2)
        self.assertLessEqual({*FOUND, *SHOWED, *range(HELD + 1, ICON + 41)}, taken)
        others = {seed for seed in SEEDS if seed <= HELD} - {*FOUND, *SHOWED}
        self.assertEqual(others & taken, {seed for seed in others if seed % 4 == 0})

    def test_the_variable_says_how_many(self):
        self.assertEqual(_in_a_run("all"), {*SEEDS})
        self.assertEqual(_in_a_run("1"), {*SEEDS})
        self.assertEqual({seed for seed in SEEDS if seed % 2 == 0} - _in_a_run("2"), set())
        self.assertLess(len(_in_a_run("")), len(_in_a_run("2")))
        for says in ("0", "-1", "some", "1.5"):
            with self.subTest(says), self.assertRaisesRegex(
                    ValueError, f"JOBOS_TEST_STATES is {re.escape(says)}. It takes `all` or a "):
                _in_a_run(says)

    def test_unittest_takes_those_and_each_that_is_named(self):
        left_out = min({*SEEDS} - _in_a_run(""))
        named = f"test_state_{left_out:03}"
        self.assertEqual(self.of(), sorted(TAKEN))
        self.assertEqual(self.of(f"States.{named}"), [left_out])
        self.assertEqual(self.of(pattern=[f"*{named}"]), [left_out])


class States(Promises):
    """One test for each state."""


def _state(seed):
    def test(self):
        self.hold(seed)
    test.__doc__ = f"The state that the number {seed} makes."
    return test


for _seed in SEEDS:
    setattr(States, f"test_state_{_seed:03}", _state(_seed))


def load_tests(loader, tests, _pattern):
    """The tests of this module, as unittest asks for them where the module is named and no test of
    it: of the states those that such a run takes. With `-k` the person names some."""
    if loader.testNamePatterns:
        return tests
    names = {f"test_state_{seed:03}" for seed in TAKEN}
    return unittest.TestSuite(
        one for of_a_class in tests for one in of_a_class
        if not isinstance(one, States) or one._testMethodName in names)


if __name__ == "__main__":
    unittest.main()
