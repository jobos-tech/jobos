"""A recorded computer for the tests of the icon's menu: its files in a temporary directory, as the
recorder and the commands write them.

The menu asks two things that lie outside of that directory, and the test gives the answers: whether
a recorder holds the ring, and what this computer can leave out of the recording. The list of what
is left out is the real one, as it is for a Mac.
"""

import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import files, paths
from jobos.client import leave_out, pairing
from jobos.client.recorder import front
from tests.test_icon_watch import Clock

NOW = time.mktime((2026, 3, 14, 14, 15, 10, 0, 0, -1))
"""A quarter past two in the afternoon by this computer's clock, wherever it stands."""

HERE = "http://127.0.0.1:8760"
"""The address of a server on the recorded computer itself."""

PICTURE, SOUND, WINDOW = front.sentences("plain", True)
[NO_WINDOWS] = front.sentences("", False)

BROUGHT = ("1Password", "Bitwarden", "Enpass", "Keeper", "KeePassXC", "Keychain Access",
           "LastPass", "MacPass", "NordPass", "Passwords", "Proton Pass", "RoboForm")
"""The names that JobOS's own list has for a Mac, twelve of them and in its order."""

SIGNAL = "org.whispersystems.signal-desktop"
FIREFOX = "org.mozilla.firefox"


class Computer(unittest.TestCase):
    """A computer that records for the job `acme` of the server that runs on it. `means` is how it
    leaves an application out, `says` what a person is told of that, and `asked` how often the
    first was asked."""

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
        self.enterContext(mock.patch.object(pairing, "time", Clock(time=lambda: self.now)))
        self.means, self.says, self.asked = "plain", [PICTURE, SOUND, WINDOW], 0
        for name, answer in (("SYSTEM", "mac"), ("how", self.how),
                             ("sentences", lambda dirs: list(self.says))):
            self.enterContext(mock.patch.object(leave_out, name, answer))
        self.held = True
        self.enterContext(mock.patch("jobos.client.cli._held", lambda dirs: self.held))
        self.pairs_with(HERE)
        self.a_server_runs()
        self.recorder_says()
        self.front_is(FIREFOX, "Firefox")

    # What is left out

    def how(self, dirs):
        self.asked += 1
        return self.means

    def added(self):
        """What the person has on the list: what the system calls each application, and its name."""
        return [(one.app, one.name) for one in leave_out.current(self.dirs).added]

    def brings(self, own):
        """JobOS's own list has these names alone, each with what a Mac calls the application, and
        the person has put nothing beside them."""
        leave_out.settings_file(self.dirs).unlink(missing_ok=True)
        self.enterContext(mock.patch.object(leave_out, "_own", lambda: tuple(
            {"name": name, "mac": apps} for name, apps in own.items())))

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
