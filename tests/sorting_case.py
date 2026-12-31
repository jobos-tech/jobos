"""What the tests of the question on workstreams share: a stand-in for `hermes`, and a job whose
agent it plays.

The stand-in answers `hermes chat -Q --query-file -` and `hermes config get plugins --json` as
Hermes Agent 1.1.2 does: it names the chat at its end, goes on in one that is there with the
toolsets with which that began, refuses other ones, and ends at an interrupt. What the agent answers
is said by the test (`answers`)."""

import functools
import json
import os
import sys
from unittest import mock

from jobos import accounts, paths
from jobos.server import asking, sorting
from tests import asking_case
from tests.workstreams_case import WorkstreamsCase

FAKE = '''"""`hermes`, played for the tests of the question on workstreams.

    python -I fake.py DIR WORDS...

In DIR stand `plugins.json`, what the settings hold of the plugins, and `does.json`, what the calls
of `hermes chat` do: a list that is taken in its order, and its last entry again and again. Each of
these calls leaves a file in `calls/`, and each program one in `pids/`."""
import json
import os
import signal
import sys
import time
from pathlib import Path

for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(encoding="utf-8", errors="replace")
place, words = Path(sys.argv[1]), sys.argv[2:]
said = sys.stdin.buffer.read().decode("utf-8") if "--query-file" in words else ""
for name in ("asked", "calls", "chats", "pids"):
    (place / name).mkdir(exist_ok=True)
(place / "pids" / str(os.getpid())).write_text("jobos")


def fail(line, status=1):
    print(line, file=sys.stderr)
    sys.exit(status)


if words[:1] != ["-p"]:
    fail("no agent is named", 2)
if words[2:] == ["config", "get", "plugins", "--json"]:
    (place / "asked" / str(time.time_ns())).touch()
    print((place / "plugins.json").read_text())
    sys.exit()
options = {"-Q": 0, "--query-file": 1, "--source": 1, "--toolsets": 1, "--resume": 1}
given, rest = {}, words[3:]
while words[2:3] == ["chat"] and rest and rest[0] in options:
    count = options[rest[0]]
    given[rest[0]], rest = rest[1:1 + count] or [True], rest[1 + count:]
if words[2:3] != ["chat"] or rest or given.get("--query-file") != ["-"] or "-Q" not in given:
    fail(f"hermes: error: unrecognized arguments: {rest}", 2)

number = len(list((place / "calls").iterdir()))
kept = place / "calls" / f"{number:03}.json"
kept.with_suffix(".tmp").write_text(json.dumps({
    "words": words, "said": said, "cwd": os.getcwd(), "holds": sorted(os.listdir()),
    "pid": os.getpid(), "yolo": os.environ.get("HERMES_YOLO_MODE")}))
os.replace(kept.with_suffix(".tmp"), kept)
steps = json.loads((place / "does.json").read_text(encoding="utf-8"))
does = steps[min(number, len(steps) - 1)]

tools = given["--toolsets"][0]
if "--resume" in given:
    [name] = given["--resume"]
    if not (place / "chats" / name).exists():
        fail(f"Session not found: {name}")
    if (place / "chats" / name).read_text() != tools:
        fail("Error: Resume retains gateway session policy; creation overrides are unsupported on "
             "resume.", 2)
else:
    name = f"local-{number:04}"
    (place / "chats" / name).write_text(tools)


def ends(status):
    print(f"\\nsession_id: {name}", file=sys.stderr, flush=True)
    sys.exit(status)


if does.get("waits"):
    signal.signal(signal.SIGINT, lambda *_: ends(130))
    (place / f"waits-{number}").touch()
    while not (place / f"go-{number}").exists():
        time.sleep(0.02)
print(does.get("notes", ""), file=sys.stderr, flush=True)
print(does.get("says", ""), flush=True)
ends(does.get("status", 0))
'''


class SortingCase(WorkstreamsCase):
    """A server with an agent that has `acme`, whose autopilot is on. Nothing is asked by itself: a
    test calls `self.look`."""

    has, on, plugins = asking_case.Case.has, asking_case.Case.on, asking_case.Case.plugins
    pids, all_gone = asking_case.Case.pids, asking_case.Case.all_gone
    end_all = asking_case.Case.end_all
    until = functools.partialmethod(asking_case.Case.until, seconds=15)

    def setUp(self):
        super().setUp()
        self.dirs = paths._under(self.root / "jobos")
        paths.prepare(self.dirs)
        self.place = self.root / "fake"
        self.home = self.place / "hermes"
        self.home.mkdir(parents=True)
        self.fake = self.place / "fake.py"
        self.fake.write_text(FAKE, encoding="utf-8")
        self.addCleanup(self.end_all)
        self.has("acme")
        self.on()
        self.answers("alone\nIt belongs to nothing else.")
        self.command = mock.patch.object(
            accounts, "hermes_command",
            side_effect=lambda: [sys.executable, "-I", str(self.fake), str(self.place)])
        for patch in (self.command, mock.patch.object(asking, "SETTLES", 5.0)):
            patch.start()
            self.addCleanup(patch.stop)
        self.sorting = sorting.Sorting(self.store, asking.Asking(self.store, self.dirs), self.dirs)

    def answers(self, *steps):
        """What the agent answers in each call from the first one on: a text, or what else the
        stand-in does, such as `status` and `notes`, or that it `waits` until `go`."""
        steps = [{"says": step} if isinstance(step, str) else step for step in steps]
        (self.place / "does.json").write_text(json.dumps(steps), encoding="utf-8")

    def look(self, stop=None):
        """Ask for every task that waits for it. -> the texts of the questions so far."""
        self.sorting.look(stop or mock.Mock(is_set=lambda: False, wait=asking_case.time.sleep))
        return self.texts()

    def calls(self):
        """The calls of `hermes chat`, in their order."""
        return [json.loads(path.read_text())
                for path in sorted((self.place / "calls").glob("*.json"))]

    def texts(self):
        return [call["said"] for call in self.calls()]

    def go(self, number=0):
        """Have the agent of this call come to its end."""
        (self.place / f"go-{number}").touch()

    def waits(self, number=0):
        """Wait until the agent is at this question."""
        self.until((self.place / f"waits-{number}").exists, f"the agent of call {number}")

    def says_of(self, task):
        """The last line of the log about a task."""
        return next(line["says"] for line in self.autopilot.log("acme") if line["task"] == task)
