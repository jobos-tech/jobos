"""What the tests of the questions to a job's agent share: a stand-in for `hermes`, and a job whose
agent it plays.

The stand-in answers `hermes chat -Q --query-file -` and `hermes config get plugins --json` as
Hermes Agent 1.1.2 does, with its refusals: a chat keeps the toolsets with which it began, and one
that Hermes makes for a name has all of them. A text that begins with `/` is a command there and
reaches no model. What the stand-in does with a question is said by the question itself, by the
first word that was typed. Hermes keeps the chats, and so does the stand-in: `recall` gives every
question of its chat.
"""

import json
import os
import signal
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import accounts, files, paths
from jobos.server import asking
from jobos.server.store import Store
from tests.test_talk import alive

FAKE = '''"""`hermes`, played for the tests of the questions to an agent.

    python -I fake.py DIR WORDS...

In DIR stand `plugins.json`, what the settings hold of the plugins, and `hermes/`, the agent's home.
Each call leaves a file in `calls/`, and each program that was started one in `pids/`."""
import json
import os
import signal
import subprocess
import sys
import time
from pathlib import Path

for stream in (sys.stdout, sys.stderr):
    # Windows gives a program an older encoding for a pipe, and Hermes puts UTF-8 in its place.
    stream.reconfigure(encoding="utf-8", errors="replace")
place, words = Path(sys.argv[1]), sys.argv[2:]
said = sys.stdin.buffer.read().decode("utf-8") if "--query-file" in words else ""
(place / "calls").mkdir(exist_ok=True)
(place / "pids").mkdir(exist_ok=True)
call = {"words": words, "said": said, "cwd": os.getcwd(), "home": os.environ.get("HERMES_HOME"),
        "apart": os.environ.get("APART"), "holds": sorted(os.listdir()), "pid": os.getpid()}
if "--image" in words:
    call["picture"] = Path(words[words.index("--image") + 1]).read_bytes().hex()
number = 0
while True:
    # Two programs that are started at one moment have two numbers.
    try:
        (place / "calls" / f"{number:03}.taken").touch(exist_ok=False)
        break
    except FileExistsError:
        number += 1
(place / "calls" / f"{number:03}.tmp").write_text(json.dumps(call))
os.replace(place / "calls" / f"{number:03}.tmp", place / "calls" / f"{number:03}.json")


def started(pid, by="jobos"):
    (place / "pids" / str(pid)).write_text(by)


def fail(line, status=1):
    print(line, file=sys.stderr)
    sys.exit(status)


started(os.getpid())
if words[:1] != ["-p"]:
    fail("no agent is named", 2)
words = words[2:]
if words == ["config", "get", "plugins", "--json"]:
    while (place / "slow").exists():
        time.sleep(0.05)
    found = json.loads((place / "plugins.json").read_text())
    if found is None:
        fail("Config key not set: plugins")
    print("a notice that Hermes prints first")
    print(json.dumps(found))
    sys.exit()

options = {"-Q": 0, "--query-file": 1, "--source": 1, "--toolsets": 1, "--resume": 1, "-c": 1,
           "--create-if-missing": 0, "--image": 1}
given, rest = {}, words[1:]
while words[:1] == ["chat"] and rest and rest[0] in options:
    count = options[rest[0]]
    given[rest[0]], rest = rest[1:1 + count] or [True], rest[1 + count:]
if words[:1] != ["chat"] or rest or given.get("--query-file") != ["-"] or "-Q" not in given:
    fail(f"hermes: error: unrecognized arguments: {rest}", 2)

(place / "chats").mkdir(exist_ok=True)
tools = given.get("--toolsets", ["every one"])
if "--resume" in given:
    name = given["--resume"][0]
    chat = place / "chats" / f"{name}.json"
    if not chat.exists():
        fail(f"Session not found: {name}\\nUse a session ID from a previous CLI run (hermes "
             "sessions list).")
    began, asked = json.loads(chat.read_text())
    print(f'\u21bb Resumed session {name} "A title" (1 user message)', file=sys.stderr)
else:
    name = f"local-{number:064x}"
    chat = place / "chats" / f"{name}.json"
    began, asked = ["every one"] if "-c" in given else tools, []
if began != tools:
    fail("Error: Resume retains gateway session policy; creation overrides are unsupported on "
         "resume. -t/--toolsets differs from this session's launch: resume without it, or start a "
         "new session to use it.", 2)
typed = said.partition(": ")[2]
asked.append(typed)
chat.write_text(json.dumps([began, asked]))
does, _, rest = typed.partition(" ")


def answer(text):
    print(text, flush=True)
    print(f"\\nsession_id: {name}", file=sys.stderr, flush=True)
    sys.exit()


def interrupted(*_):
    print(f"\\nsession_id: {name}", file=sys.stderr, flush=True)
    sys.exit(130)


if said.lstrip()[:1] in ("/", "!"):
    (place / "ran").write_text(said)
    answer("Command returned no output.")
if does == "tell":
    answer(rest)
if does == "recall":
    answer(" | ".join(asked))
if does == "empty":
    sys.exit()
if does == "much":
    sys.stdout.write("much " * 2_000_000)
    answer("")
if does == "bytes":
    sys.stdout.buffer.write(b"a \\xff b\\x1b[31m red\\x1b[0m \\x07end\\r\\nnext\\n")
    sys.stdout.flush()
    answer("")
if does == "fails":
    # Hermes prints why there is no answer where the answer would stand, and before a chat has begun
    # beside it.
    print((place / "fails.txt").read_text(encoding="utf-8"),
          file=sys.stderr if rest == "early" else sys.stdout)
    sys.exit(1)
if does == "leaves":
    # A program that goes on with the output of this one, as a gateway that it had started would.
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"])
    started(other.pid, "itself")
    answer(rest)
if does == "wait":
    signal.signal(signal.SIGINT, interrupted)
    (place / "waits").touch()
    while not (place / "go").exists():
        time.sleep(0.02)
    answer(rest)
if does == "hold":
    # The same for one of several that are asked at a time: each has a name of its own.
    signal.signal(signal.SIGINT, interrupted)
    (place / f"at-{rest}").touch()
    while not (place / f"go-{rest}").exists():
        time.sleep(0.02)
    answer(rest)
if does == "begins":
    # Hermes starts its gateway where none runs. It leads a group of its own, which Windows has not.
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    other = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(600)"],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                             stderr=subprocess.DEVNULL, start_new_session=True)
    started(other.pid, "gateway")
    (place / "waits").touch()
    time.sleep(600)
if does == "deaf":
    signal.signal(signal.SIGINT, signal.SIG_IGN)
    other = subprocess.Popen([sys.executable, "-c", "import signal, time; "
                              "signal.signal(signal.SIGINT, signal.SIG_IGN); time.sleep(600)"])
    started(other.pid, "itself")
    (place / "waits").touch()
    time.sleep(600)
fail(f"no such question: {does}", 2)
'''

ON = {"enabled": ["jobos", "other"], "disabled": []}


def gone(pid):
    """Whether no process of this number runs any more."""
    return not alive(pid)


class Clock:
    def __init__(self, now=1_773_480_000.0):
        self.now = now

    def __call__(self):
        return self.now


class Case(unittest.TestCase):
    """A server's records with the jobs `acme` and `globex`, and an agent that has `acme`."""

    LONGEST = 60.0
    SETTLES = 5.0

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(files.patiently, tmp.cleanup)
        self.root = Path(tmp.name)
        self.dirs = paths._under(self.root / "jobos")
        paths.prepare(self.dirs)
        self.clock = Clock()
        self.store = Store(self.root / "server.db", clock=self.clock)
        self.addCleanup(self.store.close)
        self.store.add_job("acme", "Acme Ltd")
        self.store.add_job("globex")
        self.place = self.root / "fake"
        self.home = self.place / "hermes"
        self.home.mkdir(parents=True)
        (self.home / "config.yaml").write_text("plugins: {}\n")
        self.gateway(os.getpid())
        self.fake = self.place / "fake.py"
        self.fake.write_text(FAKE, encoding="utf-8")
        self.addCleanup(self.end_all)
        self.has("acme")
        self.on()
        for name, value in (("LONGEST", self.LONGEST), ("SETTLES", self.SETTLES)):
            patch = mock.patch.object(asking, name, value)
            patch.start()
            self.addCleanup(patch.stop)
        self.command = mock.patch.object(
            accounts, "hermes_command",
            side_effect=lambda: [sys.executable, "-I", str(self.fake), str(self.place)])
        self.command.start()
        self.addCleanup(self.command.stop)
        self.asking = asking.Asking(self.store, self.dirs)
        self.addCleanup(self.asking.end)

    # The agent

    def has(self, *jobs, profile=None, home=None):
        """JobOS's list says that the agent was given these jobs, the last one at the end."""
        files.write_json(self.dirs.config / "agents.json", [
            {"home": str(home or self.home), "profile": profile, "job": job} for job in jobs])

    def on(self, job="acme", **more):
        """The agent's settings have the plugin, which is on and set to this job."""
        kept = {"job": job, "state_file": str(self.dirs.state / "server.json")} | more
        self.plugins(ON | {"entries": {"jobos": {"settings": kept}}})

    def plugins(self, kept):
        """What the agent's settings hold of the plugins. Hermes writes its file anew with them."""
        (self.place / "plugins.json").write_text(json.dumps(kept))
        self.written = getattr(self, "written", 0) + 1
        (self.home / "config.yaml").write_text(f"plugins: {{}}\n# {self.written}\n")

    def gateway(self, pid):
        """Hermes's gateway runs as this process. One that was killed leaves its number behind."""
        files.write_json(self.home / "gateway.pid", {"pid": pid})

    def calls(self, word="chat"):
        """The calls of `hermes` with this word, in their order."""
        found = [json.loads(path.read_text())
                 for path in sorted((self.place / "calls").glob("*.json"))]
        return [call for call in found if call["words"][2] == word]

    def chat(self):
        """The identifier under which the stand-in keeps the newest chat."""
        return max(path.stem for path in (self.place / "chats").iterdir())

    def pids(self, by=""):
        """The numbers of the programs of a test: of every one, or of those that `jobos` started, or
        the stand-in `itself`."""
        return [int(path.name) for path in (self.place / "pids").glob("*")
                if by in path.read_text()]

    def that_end(self):
        """The programs of a test that end with the command. What the command itself has started
        can be Hermes's gateway on Windows, and is left there."""
        return self.pids("jobos" if files.WINDOWS else "")

    def all_gone(self, pids):
        self.until(lambda: all(map(gone, pids)), "the end of the programs")

    def end_all(self):
        """No program of a test outlives it, also where the test has failed."""
        for pid in self.pids():
            if not gone(pid):
                try:
                    os.kill(pid, signal.SIGKILL if os.name == "posix" else signal.SIGTERM)
                except OSError:
                    pass

    # Asking

    def ask(self, text, job="acme"):
        """Ask, and return the question as the page is told of it."""
        self.asking.begin(job, text)
        return self.last(job)

    def last(self, job="acme"):
        return self.asking.told(job)["questions"][-1]

    def aside(self, chat, text, job="acme", **way):
        """Ask in a chat of another part of the server, which waits for the answer in a thread.
        Returns what gives that answer once it is there."""
        came = []
        thread = threading.Thread(
            target=lambda: came.append(self.asking.ask(job, chat, text, **way)), daemon=True)
        thread.start()
        self.addCleanup(thread.join, 30)
        self.addCleanup(self.asking.end)

        def answer():
            thread.join(30)
            self.assertTrue(came, f"no answer in the chat {chat}")
            return came[0]
        return answer

    def until(self, held, what="it", seconds=30):
        """Wait until `held` gives something, and return that. `what` names it where it does not
        come, or is called then to say so."""
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            found = held()
            if found:
                return found
            time.sleep(0.02)
        self.fail(f"{what() if callable(what) else what} did not come within {seconds} seconds")

    def over(self, job="acme"):
        """The last question once the agent is done with it."""
        return self.until(lambda: self.last(job)["state"] not in ("looking", "stopping")
                          and self.last(job), "the end of the question")

    def answered(self, text, job="acme"):
        """What the agent answers to a question."""
        self.ask(text, job)
        found = self.over(job)
        self.assertEqual((found["state"], found["says"]), ("answered", ""), found)
        return found["answer"]

    def waits(self):
        """Wait until the agent is at the question."""
        self.until((self.place / "waits").exists, "the agent at its question")
