"""What the tests of the turns share: a stand-in for `hermes`, and a job whose agent it plays.

The stand-in answers `hermes chat -Q --query-file -` and `hermes config get plugins --json` as
Hermes Agent 1.1.2 does: it names a chat before the agent begins and after it, goes on in one that
has the name already, refuses one that was deleted, and ends a turn at an interrupt. What the agent
does is said by the test (`does`), and what it stores is stored by the test in its place
(`stores`)."""

import functools
import json
import os
import sys
import threading
from unittest import mock

from jobos import accounts, paths, talk
from jobos.hermes_plugin import readers
from jobos.server import asking, waking
from tests import asking_case
from tests.autopilot_case import DONE, AutopilotCase

FAKE = '''"""`hermes`, played for the tests of the turns.

    python -I fake.py DIR WORDS...

In DIR stand `plugins.json`, what the settings hold of the plugins, and `does.json`, what the calls
of `hermes chat` do: a list that is taken in its order, and its last entry again and again. Each of
these calls leaves a file in `calls/`, each chat one in `chats/`, and each program one in
`pids/`."""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

for stream in (sys.stdout, sys.stderr):
    stream.reconfigure(encoding="utf-8", errors="replace")
place, words = Path(sys.argv[1]), sys.argv[2:]
said = sys.stdin.buffer.read().decode("utf-8") if "--query-file" in words else ""
for name in ("asked", "calls", "chats", "pids"):
    (place / name).mkdir(exist_ok=True)


def started(pid, by="jobos"):
    (place / "pids" / str(pid)).write_text(by)


def patiently(action, *given):
    """Do it, and again for some seconds while Windows refuses it. Windows replaces no file that
    another program has open, and at times opens none that is being replaced. Each call looks for
    its chat in the files of all, so calls side by side meet that, for a moment. Nothing else
    refuses anything here."""
    for _ in range(100):
        try:
            return action(*given)
        except PermissionError:
            time.sleep(0.02)
    return action(*given)


def whole(path, kept):
    part = path.with_suffix(f".{os.getpid()}")
    part.write_text(json.dumps(kept))
    patiently(os.replace, part, path)


def fail(line, status=1):
    print(line, file=sys.stderr)
    sys.exit(status)


started(os.getpid())
if words[:1] != ["-p"]:
    fail("no agent is named", 2)
if words[2:] == ["config", "get", "plugins", "--json"]:
    (place / "asked" / str(time.time_ns())).touch()
    found = json.loads((place / "plugins.json").read_text())
    if found is None:
        fail("Config key not set: plugins")
    print(json.dumps(found))
    sys.exit()

options = {"-Q": 0, "--query-file": 1, "--source": 1, "--resume": 1, "-c": 1,
           "--create-if-missing": 0}
given, rest = {}, words[3:]
while words[2:3] == ["chat"] and rest and rest[0] in options:
    count = options[rest[0]]
    given[rest[0]], rest = rest[1:1 + count] or [True], rest[1 + count:]
if words[2:3] != ["chat"] or rest or given.get("--query-file") != ["-"] or "-Q" not in given:
    fail(f"hermes: error: unrecognized arguments: {rest}", 2)

number = 0
while True:
    try:
        os.close(os.open(place / "calls" / f"{number:03}", os.O_CREAT | os.O_EXCL))
        break
    except FileExistsError:
        number += 1
whole(place / "calls" / f"{number:03}.json", {
    "words": words, "said": said, "cwd": os.getcwd(), "pid": os.getpid(),
    "hermes": {key: value for key, value in os.environ.items() if key.startswith("HERMES_")}})
steps = json.loads((place / "does.json").read_text(encoding="utf-8"))
does = steps[min(number, len(steps) - 1)]

chats = {path.stem: json.loads(patiently(path.read_text))
         for path in (place / "chats").glob("*.json")}
name = given.get("--resume", [None])[0]
if name is None:
    title = given["-c"][0]
    name = next((one for one, kept in chats.items() if kept["title"] == title), None)
    if name is None:
        name = f"local-{number:064x}"
        chats[name] = {"title": title, "source": given["--source"][0], "said": []}
elif name not in chats:
    fail(f"Session not found: {name}\\nUse a session ID from a previous CLI run (hermes sessions "
         "list).")
if does.get("refuses"):
    fail(f"hermes-refusal-reason: {does['refuses']}\\nThis chat is open in another Hermes "
         "window/terminal. Use it there, or start a new chat here.")
if not does.get("nameless"):
    print(f"Session {name} found but has no messages. Starting fresh." if not chats[name]["said"]
          else f\'\u21bb Resumed session {name} "A title" (1 user message, 2 total messages)\',
          file=sys.stderr, flush=True)
chats[name]["said"].append(said)
whole(place / "chats" / f"{name}.json", chats[name])


def ends(status):
    print(f"\\nsession_id: {name}", file=sys.stderr, flush=True)
    sys.exit(status)


if does.get("deaf"):
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    other = subprocess.Popen([sys.executable, "-c", "import signal, time; "
                              "signal.signal(signal.SIGINT, signal.SIG_IGN); time.sleep(600)"])
    started(other.pid, "itself")
def interrupted(*_):
    if does.get("detaches"):
        print("Detached; accepted work continues at the gateway.", file=sys.stderr, flush=True)
        os._exit(130)
    ends(130)


if does.get("waits") or does.get("deaf"):
    if not does.get("deaf"):
        signal.signal(signal.SIGINT, interrupted)
    (place / f"waits-{number}").touch()
    while not (place / f"go-{number}").exists():
        time.sleep(0.02)
if does.get("dies"):
    os.kill(os.getpid(), signal.SIGTERM)
print(does.get("notes", ""), file=sys.stderr, flush=True)
print(does.get("says", ""), flush=True)
ends(does.get("status", 0))
'''


class WakingCase(AutopilotCase):
    """A server with an agent that has `acme`, of which the autopilot is on. Nothing looks at the
    records by itself: a test calls `self.waking.look`."""

    SETTLES = 5.0

    has, on, plugins = asking_case.Case.has, asking_case.Case.on, asking_case.Case.plugins
    pids, all_gone = asking_case.Case.pids, asking_case.Case.all_gone
    that_end = asking_case.Case.that_end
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
        self.servers = []
        self.addCleanup(self.collected)
        self.addCleanup(self.end_all)
        self.has("acme")
        self.on()
        self.gateway()
        self.marked()
        self.does({"says": "I have looked at it."})
        self.command = mock.patch.object(
            accounts, "hermes_command",
            side_effect=lambda: [sys.executable, "-I", str(self.fake), str(self.place)])
        for patch in (self.command, mock.patch.object(asking, "SETTLES", self.SETTLES)):
            patch.start()
            self.addCleanup(patch.stop)
        # The servers of a test are over by then, and their threads end soon after that. One of them
        # can be about to start its program, and would find the person's own `hermes` once the
        # stand-in is gone, or have a program write into a directory that is being removed.
        self.addCleanup(self.waits_no_more, seconds=60)
        self.waking = self.server()

    def server(self):
        """What a server that starts now has the agent work with."""
        made = waking.Waking(self.store, asking.Asking(self.store, self.dirs), self.dirs)
        made.begin()
        self.servers.append(made)
        self.addCleanup(made.end)
        return made

    def waits_no_more(self, seconds=15):
        """Wait until no server of this process waits for a program."""
        self.until(lambda: not any(one.name == "jobos-turn" for one in threading.enumerate()),
                   "the end of the threads", seconds=seconds)

    def collected(self):
        """The programs that a server has left at work, once they were ended: the process of a test
        goes on, and has to take their end. One that began a moment ago has not left its number for
        `end_all` yet."""
        for one in self.servers:
            for left in one._runs.values():
                if left.child is not None and left.child.poll() is None:
                    talk.end_with_all(left.child)

    def does(self, *steps):
        """What the agent does in each call from the first one on: `says` its last words, has
        `notes` and a `status`, `waits` until `go`, is `deaf` to an interrupt, or is `nameless`
        until it ends. Hermes `refuses` the chat with a word, `detaches` at an interrupt and goes
        on, or `dies` without a word."""
        (self.place / "does.json").write_text(json.dumps(steps), encoding="utf-8")

    def gateway(self, runs=True):
        """Have a gateway of Hermes run, or none: the process of this test is taken for it."""
        noted = self.home / "gateway.pid"
        if runs:
            noted.write_text(json.dumps({"pid": os.getpid()}))
        else:
            noted.unlink()

    def marked(self, is_there=True, agent="default"):
        """Have the plugin that this gateway loaded for an agent be the present one, which has left
        its mark, or one of before an update."""
        mark = self.dirs.state / readers.PLACE / readers.mark(agent, os.getpid())
        mark.parent.mkdir(exist_ok=True)
        if is_there:
            mark.touch()
        else:
            mark.unlink()

    def calls(self):
        """The calls of `hermes chat`, in their order."""
        return [json.loads(path.read_text())
                for path in sorted((self.place / "calls").glob("*.json"))]

    def chats(self):
        """The chats that Hermes keeps, by their identifiers."""
        return {path.stem: json.loads(path.read_text())
                for path in (self.place / "chats").glob("*.json")}

    def waits(self, number=0):
        """Wait until the agent is at work in this call."""
        self.until((self.place / f"waits-{number}").exists, f"the agent of call {number}")

    def go(self, number=0):
        """Have the agent of this call come to its end."""
        (self.place / f"go-{number}").touch()

    def stores(self, turn, outcome=DONE, job="acme", named=True):
        """What the tool of the agent does: it stores an outcome from the chat of the turn. Hermes
        names that soon after the agent has begun, and a thread of the server notes it. One that is
        not `named` is known only at the end."""
        if named:
            self.until(lambda: self.turn(turn, job)["session"], f"the chat of turn {turn}")
        return self.autopilot.outcome(job, turn, outcome, self.dirs.data,
                                      self.turn(turn, job)["session"])

    def ended(self, *turns):
        """Wait until the program of each of these turns has ended, as the records have it. -> the
        rows."""
        self.until(lambda: all(self.turn(turn)["ended"] is not None for turn in turns),
                   "the end of the turns")
        return [self.turn(turn) for turn in turns]

    def begins(self):
        """Look once, and have no agent come to its end before the look is over. The first one that
        meets what every task meets has the job rest, and none begins after that. So where a slow
        disk holds the look up, fewer begin than may."""
        over, worked = threading.Event(), self.waking._worked

        def works(*given):
            came = worked(*given)
            over.wait(15)
            return came
        with mock.patch.object(self.waking, "_worked", works):
            self.waking.look()
        over.set()

    def cut_off(self, *turns):
        """Wait until each of these turns was cut off by what meets every task, and waits again. ->
        the rows. Where that does not come it says how each of them stands."""
        def stand():
            return "the turns that are cut off (" + "; ".join(
                f"{row['id']} {row['state']}, chat {row['chat']}, {row['fault'] or 'no fault'}"
                if row["chat"] else f"{row['id']} {row['state']}, no chat"
                for row in map(self.turn, turns)) + ")"
        self.until(lambda: all((row["state"], row["chat"] is None) == ("waits", False)
                               for row in map(self.turn, turns)), stand)
        return [self.turn(turn) for turn in turns]

    def at_work(self, **does):
        """A task that was handed over, with its agent at work on it. -> its number and that of the
        turn. The server knows the chat by then, where Hermes names it before the end."""
        self.does({"waits": True, "says": "Done.", **does})
        number = len(self.calls())
        task, turn = self.hand()
        self.waking.look()
        self.waits(number)
        if not does.get("nameless"):
            self.until(lambda: self.turn(turn)["session"], "the identifier of the chat")
        return task, turn
