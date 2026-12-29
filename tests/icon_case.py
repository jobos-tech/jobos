"""A recorded computer for the tests of the icon's menu: its files in a temporary directory, as the
recorder and the commands write them, and what `icon_menu` asks of the modules around it.

What is left out is this module's own (`LeaveOut`), so that a test decides what is on the list. Of
the other functions a stand-in takes the place of one that this JobOS lacks, in the form in which
`icon_menu` calls it, and of no other.
"""

import importlib
import inspect
import os
import re
import sys
import tempfile
import time
import types
import unittest
from pathlib import Path
from typing import NamedTuple
from unittest import mock

import jobos.client
# With all that it imports, before a stand-in is in its place. A module that is imported for the
# first time while one is would keep it, for the tests of every other module in this process.
import jobos.client.cli
from jobos import files, paths
from jobos.client import describe, pairing
from jobos.client.recorder import supervisor

NOW = time.mktime((2026, 3, 14, 14, 15, 10, 0, 0, -1))
"""A quarter past two in the afternoon by this computer's clock, wherever it stands."""

HERE = "http://127.0.0.1:8760"
"""The address of a server on the recorded computer itself."""

PICTURE = ("An application on this list is in no picture and in no word that JobOS takes from your "
           "screen, from the moment its window comes up until it has gone.")
SOUND = ("The sound goes on, so that a call does not end because you look up a password; a call in "
         "an application on the list is recorded with the rest of the sound, so pause JobOS for "
         "it.")
WINDOW = ("JobOS goes by the application's own window: what another program shows of it, such as "
          "its title in the task bar, a notification, a page in the browser or a text that you "
          "copied, is recorded, and what was recorded before stays.")
NO_WINDOWS = ("This desktop tells no program which windows are open, so JobOS leaves nothing out "
              "here: your password manager is recorded like everything else. Pause the recording "
              "before you open it: `jobos client pause --for 5m`.")

BROUGHT = ("1Password", "Bitwarden", "Enpass", "Keeper", "KeePassXC", "Keychain Access",
           "LastPass", "MacPass", "NordPass", "Passwords", "Proton Pass", "RoboForm")
"""The names that JobOS's own list has for a Mac, twelve of them and in its order."""

SIGNAL = "org.whispersystems.signal-desktop"
FIREFOX = "org.mozilla.firefox"


class Item(NamedTuple):
    text: str
    key: str = ""
    items: tuple["Item", ...] = ()


class Shown(NamedTuple):
    state: str
    menu: tuple[Item, ...]


class Listed(NamedTuple):
    """An application on the list of what is left out."""
    app: str
    name: str


class LeaveOut(types.ModuleType):
    """`jobos.client.leave_out` with a list that the test makes. It has an entry for each identifier
    of an application, and takes off all that have a name, whatever the case of its letters.
    `refuses` is an error that reading or changing the list ends with."""

    def __init__(self):
        super().__init__("jobos.client.leave_out")
        self.added, self.brought = [], [Listed(name.lower(), name) for name in BROUGHT]
        self.means, self.says, self.asked = "plain", [PICTURE, SOUND, WINDOW], 0
        self.refuses = None

    def _open(self):
        if self.refuses is not None:
            raise self.refuses

    def current(self, dirs):
        self._open()
        return types.SimpleNamespace(added=list(self.added), brought=list(self.brought),
                                     taken_off=[])

    def add(self, dirs, app, name):
        self._open()
        self.added.append(Listed(app, name))

    def remove(self, dirs, name):
        self._open()
        left = [[one for one in listed if one.name.lower() != name.lower()]
                for listed in (self.added, self.brought)]
        if left == [self.added, self.brought]:
            raise ValueError(f"nothing with the name {name} is on the list")
        self.added, self.brought = left

    def kept_in(self, dirs):
        return Path(supervisor.load_config(dirs.config / "recorder.json")["state_dir"])

    def how(self, dirs):
        self.asked += 1
        return self.means

    def sentences(self, dirs):
        return list(self.says)


def word(status, front, now, held, paused, system=sys.platform):
    """The state and its sentence, for the states that these tests make."""
    gate = (status.get("capture") or {}).get("gate")
    if not describe.runs(status, now, held) or gate == "unbound":
        return "stopped", "JobOS has stopped. Nothing is recorded."
    if paused is not None:
        end = re.match(r"until (\d+)", paused)
        lasts = (time.strftime("until %H:%M", time.localtime(int(end[1]))) if end
                 else "for a deletion" if paused else "until you resume it")
        return "paused", f"JobOS is paused {lasts}. Nothing is recorded."
    if status.get("ring_away"):
        return "cannot", ("The recorder runs and records nothing, because its ring is not found. "
                          + status["ring_away"])
    if gate == "consent_needed":
        return "cannot", "macOS does not let JobOS record the screen. Nothing is recorded."
    if gate == "locked":
        return "paused", "The recorder runs. The screen is locked, so nothing is recorded."
    if front.get("error"):
        return "cannot", f"JobOS cannot tell which windows are open ({front['error']})."
    for name in front.get("left_out", ()):
        return "left_out", (f"{name} is left out. The rest is recorded."
                            if front.get("how") == "cut" else
                            f"A window of {name} can be seen, so no picture is recorded. The "
                            "sound goes on.")
    return "recording", "JobOS records the screen and the sound."


def pause(flag, until=None):
    files.write_atomic(flag, "" if until is None else f"until {int(until)} since {int(NOW)}")


def persons(whose):
    return whose == "" or whose is not None and whose.startswith("until ")


class Clock:
    """The clock of a module, which the test moves. The rest of the module `time` is the real
    one."""

    def __init__(self, computer):
        self.time = lambda: computer.now

    def __getattr__(self, name):
        return getattr(time, name)


def lacks_an_end():
    """Whether `pairing.pause` makes no pause with an end."""
    return "until" not in inspect.signature(pairing.pause).parameters


class Computer(unittest.TestCase):
    """A computer that records for the job `acme` of the server that runs on it."""

    system = "darwin"

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(files.patiently, tmp.cleanup)
        self.home = Path(tmp.name)
        self.enterContext(mock.patch.dict(os.environ, {"JOBOS_HOME": str(self.home)}))
        self.dirs = paths.prepare(paths.dirs())
        self.ring = pairing.ring_dir(self.dirs)
        self.ring.mkdir()
        self.flag, self.now = pairing.paused_flag(self.dirs), NOW
        self.leave_out = LeaveOut()
        self.enterContext(mock.patch.object(jobos.client, "leave_out", self.leave_out,
                                            create=True))
        self.enterContext(mock.patch.dict(sys.modules, {
            "jobos.client.leave_out": self.leave_out}))
        try:
            importlib.import_module("jobos.client.icon")
        except ImportError:
            made = types.ModuleType("jobos.client.icon")
            made.Item, made.Shown = Item, Shown
            self.enterContext(mock.patch.object(jobos.client, "icon", made, create=True))
            self.enterContext(mock.patch.dict(sys.modules, {"jobos.client.icon": made}))
        for module, name, function, missing in (
                (describe, "word", word, not hasattr(describe, "word")),
                (pairing, "persons", persons, not hasattr(pairing, "persons")),
                (pairing, "pause", pause, lacks_an_end())):
            if missing:
                self.enterContext(mock.patch.object(module, name, function, create=True))
        self.enterContext(mock.patch.object(pairing, "time", Clock(self)))
        self.held = True
        self.enterContext(mock.patch("jobos.client.cli._held", lambda dirs: self.held))
        self.pairs_with(HERE)
        self.a_server_runs()
        self.recorder_says()
        self.front_is(FIREFOX, "Firefox")

    # What lies on the disk

    def pairs_with(self, server):
        self.known = pairing.Pairing(server=server, client="c_0123456789ab", token="a-token",
                                     job={"slug": "acme", "name": "Acme Ltd"})
        pairing.save(self.dirs, self.known)

    def a_server_runs(self, host="127.0.0.1", port=8760, pid=None):
        """The note of a server on this computer. Without a number it is of this process, which is
        there."""
        files.write_json(self.dirs.state / "server.json", {
            "host": host, "port": port, "pid": os.getpid() if pid is None else pid})

    def recorder_says(self, gate="recording", ago=2, **more):
        """The status of a recorder that has written it so many seconds ago."""
        files.write_json(self.ring / "status.json", {
            "written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(self.now - ago)),
            "pid": 4711, "started": "one start", "video": {"state": "running"},
            "audio": {"state": "running"}, "capture": {"gate": gate, "error": ""}, **more})

    def front_is(self, app=None, name=None, left_out=(), how="plain", ago=1.0, **more):
        """What was seen at the last look at the windows, so many seconds ago."""
        front = {} if app is None else {"front": {"app": app, "name": name}}
        files.write_json(self.dirs.state / "front" / "now.json", {
            "at": self.now - ago, **front, "left_out": list(left_out), "how": how, "error": "",
            **more})

    def server_is_away(self, since, **more):
        """The recorder's note of a server that has not answered since this moment."""
        files.write_json(self.dirs.state / "unanswered.json", {
            "server": self.known.server, "client": self.known.client, "since": int(since),
            **more})


def drawn(menu, depth=0):
    """A menu as text: each item in a line, with its key in brackets, and what is below an item
    behind four more spaces. A row of dashes is the line between two groups."""
    lines = []
    for item in menu:
        text = item.text or "--------"
        lines.append("    " * depth + text + (f"  [{item.key}]" if item.key else ""))
        lines += drawn(item.items, depth + 1).splitlines()
    return "\n".join(lines)
