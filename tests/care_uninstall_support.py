"""A computer on which JobOS is set up, for the tests of `jobos uninstall`.

Everything is in a temporary directory: the account, JobOS's directories, the system's temporary
directory, the directory for sockets, uv's directory for tools and Hermes's agents. The system's
own tools are the stand-in of `tests/test_autostart.py`, `hermes` is that of
`tests/test_care_agents_remove.py`, and every other program that the command runs is the one
below. A test that forgot one of them would find no program at all: the `PATH` is one directory of
the test's.
"""

import contextlib
import hashlib
import io
import json
import os
import plistlib
import re
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import autostart, cli, connect, files, hermes, paths, ring, uninstall, update
from jobos.client import deletions, pairing
from jobos.server import run as server_run
from jobos.server.store import Store
from jobos.setup import Terminal
from tests import connect_support
from tests.test_autostart import PYTHON, Fixture, Registry
from tests.test_care_agents_remove import EVENING, MINE, STOCK

T0 = 1773483300  # 2026-03-14 10:15:00 UTC, the beginning of a period
TOKEN = "the-token-from-pairing"

TOOLS = r'''"""A stand-in for `uv`, `tccutil`, `defaults`, `ps` and `powershell`: the first argument
says which. Every call is added to `tools.json` in the directory that FAKE_ROOT names, with whether
the helper application was there at that moment. FAKE_REFUSES holds the beginning of a call that
ends with an error, FAKE_REFUSAL what it says then, and FAKE_LISTS what a list of the programs that
run holds. FAKE_ENVIRONMENTS has, by the number of a program, what `ps` shows behind its line when
it is asked for that one alone.
"""
import json
import os
import shutil
import sys
from pathlib import Path

root = Path(os.environ["FAKE_ROOT"])
words = sys.argv[1:]
log = root / "tools.json"
calls = json.loads(log.read_text(encoding="utf-8")) if log.exists() else []
app = Path.home() / "Applications" / "JobOS.app"
log.write_text(json.dumps(calls + [words + [app.exists()]]), encoding="utf-8")
if os.environ.get("FAKE_REFUSES") and " ".join(words).startswith(os.environ["FAKE_REFUSES"]):
    print(os.environ.get("FAKE_REFUSAL", "that did not work"), file=sys.stderr)
    sys.exit(1)
tools = Path(os.environ.get("UV_TOOL_DIR") or root / "tools")     # as uv has it
answers = {("uv", "tool", "dir"): tools, ("uv", "python", "dir"): root / "pythons",
           ("uv", "cache", "dir"): root / "cache"}
if tuple(words) in answers:
    print("a notice that uv prints first")
    print(answers[tuple(words)])
elif words == ["uv", "tool", "uninstall", "jobos"]:
    shutil.rmtree(tools / "jobos")
elif words[0] == "ps" and "-p" in words:
    lines = [line.split(None, 2) for line in os.environ.get("FAKE_LISTS", "").splitlines()]
    behind = json.loads(os.environ.get("FAKE_ENVIRONMENTS", "{}")).get(words[-1], "")
    print("".join(line[2] + behind for line in lines if line[0] == words[-1]))
elif words[0] in ("ps", "powershell"):
    sys.stdout.buffer.write(os.environ.get("FAKE_LISTS", "").encode("utf-8"))
elif words == ["getconf", "DARWIN_USER_CACHE_DIR"]:
    print(root / "caches of the Mac", end="/\n")
elif words[0] not in ("tccutil", "defaults", "chrome-use"):
    sys.exit(f"no stand-in for {words}")
'''

RECEIPT = '''[tool]
requirements = [{ name = "jobos", url = "https://example.com/jobos.tar.gz" }%s]
entrypoints = [{ name = "jobos", install-path = "/home/you/.local/bin/jobos", from = "jobos" }]
'''


placed_one_by_one = unittest.skipUnless(
    paths.dirs({"XDG_DATA_HOME": os.path.abspath("/x")}, home="/h").data.parent
    == Path(os.path.abspath("/x")), "only on Linux do variables place the directories one by one")
"""For a test in which one of JobOS's three directories is another one or lies in it."""


class RunKeys(Registry):
    """The registry's stand-in, which can also be asked for each value of a key in turn. As the
    real one, it refuses a key at the call and not where the key is used."""

    def OpenKey(self, root, path, reserved=0, access=Registry.KEY_READ):
        if self.refuses:
            raise PermissionError(13, "Access is denied")
        if path not in self.keys:
            raise self.missing()
        return super().OpenKey(root, path, reserved, access)

    def EnumValue(self, key, index):
        try:
            name, value = list(self.keys[key[0]].items())[index]
        except IndexError:
            raise OSError(259, "No more data is available") from None
        return name, value, self.REG_SZ


def begins(dirs, since):
    """Have the pairing begin at this moment. A recording that is older is of an earlier one, and
    those of the tests are from March 2026."""
    note = pairing.recorded_for_file(dirs)
    files.write_json(note, {**files.read_json(note), "since": since})


def listing(*roots, but=None):
    """Everything below these directories: of each entry its kind and mode, its size, when it was
    last written, and what is in it. The directory `but` is left out."""
    found = {}
    for root in roots:
        for at, below, names in os.walk(root):
            below[:] = [name for name in below if os.path.join(at, name) != str(but)]
            for name in ["", *below, *names]:
                path = os.path.join(at, name) if name else at
                info = os.lstat(path)
                held = ""
                if os.path.islink(path):
                    held = os.readlink(path)
                elif os.path.isfile(path):
                    held = hashlib.sha256(Path(path).read_bytes()).hexdigest()
                found[path] = (info.st_mode, info.st_size, info.st_mtime_ns, held)
    return found


POWERSHELLS = [found for name in ("powershell", "pwsh") if (found := shutil.which(name))]
"""Those that are there: the one that every Windows has, and the newer one."""


def in_powershell(powershell, line):
    """Run a line as a person does in this PowerShell. Returns what it wrote."""
    said = subprocess.run([powershell, "-NoProfile", "-NonInteractive", "-Command", line],
                          capture_output=True, text=True, timeout=120)
    if said.returncode:
        raise AssertionError(f"{line}\n{said.stdout}{said.stderr}")
    return said.stdout


def words_in_windows_powershell(line):
    """The words that a program gets of a line of this command in Windows PowerShell 5.1. A word
    with a blank in it is handed on between two quotation marks and is not changed for them, so a
    backslash at its end makes the second mark a letter. Of an empty word a blank is left.

    Between double quotation marks, of which it knows three more, it puts the value of a variable in
    and takes a backtick out. No variable has a value here."""
    marks, double = "['\u2018-\u201b]", "[\"\u201c-\u201e]"
    words = [plain or re.sub(f"({marks}){marks}", r"\1", quoted) or re.sub(r"\$\w+|`", "", read)
             for quoted, read, plain in re.findall(
                 f"'((?:[^'\u2018-\u201b]|{marks}{marks})*)'"
                 f"|{double}([^\"\u201c-\u201e]*){double}|([^'\"\u201c-\u201e ]+)", line)]
    return uninstall._words_of_windows(" ".join(
        f'"{word}"' if re.search(r"\s", word) else word for word in words))


def words_in_cmd(line):
    """The words that a program gets of a line of this command in `cmd`. It puts the value of a
    variable in, also between quotation marks, and hands on the rest as it stands."""
    return uninstall._words_of_windows(re.sub("%OS%|!OS!", "Windows_NT", line))


class Computer(Fixture):
    """An account on which nothing of JobOS is set up yet, but for the tool."""

    def setUp(self):
        super().setUp()
        for name in ("temp", "runtime", "tools", "hermes"):
            (self.tmp / name).mkdir()
        self.temp, self.runtime = self.tmp / "temp", self.tmp / "runtime"
        self.agents = self.tmp / "hermes"
        (self.agents / "calls.json").write_text("[]", encoding="utf-8")
        self.script = self.tmp / "tools.py"
        self.script.write_text(TOOLS, encoding="utf-8")
        (self.tmp / "hermes.py").write_text(STOCK, encoding="utf-8")
        self.uv = self.put(self.bin / ("uv.exe" if os.name == "nt" else "uv"))
        self.uv.chmod(0o755)
        self.programs = {"uv", "ffmpeg"}
        self.agent_commands = set()     # of the AI agents that are here (`connect_support.FAKE`)
        self.have_jobos = set()     # the other Pythons that have a JobOS of their own
        (self.tmp / "agent.py").write_text(connect_support.FAKE, encoding="utf-8")
        self.hermes = [PYTHON, str(self.tmp / "hermes.py")]
        self.listed = []        # what `_processes` tells
        self.became = []        # what this command has gone on as
        self.gone = []          # what is said once that has ended well
        self.here = self.tmp    # the directory in which the command is started
        self.prefix = self.tmp / "tools" / "jobos"
        self.package = self.prefix / "lib" / "jobos"
        self.uvs_line = f"{shlex.join([PYTHON, str(self.script), 'uv'])} tool uninstall jobos"
        self.receipt()
        for change in (
                mock.patch.dict(os.environ, {"XDG_RUNTIME_DIR": str(self.runtime),
                                             "FAKE_HERMES_ROOT": str(self.agents)}),
                mock.patch.object(tempfile, "tempdir", str(self.temp)),
                mock.patch.object(uninstall, "program", self.a_program),
                mock.patch.object(uninstall, "_prefix", lambda: self.prefix),
                mock.patch.object(uninstall, "_package", lambda: self.package),
                mock.patch.object(uninstall, "_processes", lambda: self.listed),
                mock.patch.object(uninstall, "_become", self.becomes),
                mock.patch.object(connect, "program", self.an_agent),
                mock.patch.object(connect, "_system", lambda: self.SYSTEM),
                mock.patch.object(update, "_has_jobos", self.have_jobos.__contains__),
                mock.patch.object(hermes, "program", lambda: self.hermes)):
            change.start()
            self.addCleanup(change.stop)
        for name in ("FAKE_REFUSES", "FAKE_REFUSAL", "FAKE_LISTS", "XDG_BIN_HOME",
                     "FAKE_HERMES_FAILS", "FAKE_AGENT", "CLAUDE_CONFIG_DIR", "CODEX_HOME",
                     "GEMINI_CLI_HOME", "COPILOT_HOME", "HF_HUB_CACHE", "HF_HOME",
                     "XDG_CACHE_HOME"):
            os.environ.pop(name, None)

    @property
    def dirs(self):
        return paths.dirs()

    def receipt(self, *beside, text=None):
        """The tool's environment with uv's receipt, which names these packages beside it."""
        self.prefix.mkdir(parents=True, exist_ok=True)
        named = "".join(f', {{ name = "{name}" }}' for name in beside)
        (self.prefix / "uv-receipt.toml").write_text(text or RECEIPT % named, encoding="utf-8")

    def a_program(self, name):
        """In the place of `uninstall.program`."""
        if name == "hermes":
            return self.hermes
        return [PYTHON, str(self.script), name] if name in self.programs else None

    def an_agent(self, name):
        """In the place of `connect.program`."""
        return [PYTHON, str(self.tmp / "agent.py"), name] if name in self.agent_commands else None

    def becomes(self, command, gone=uninstall.GONE):
        """In the place of `uninstall._become`, which this process would not come back from."""
        self.became.append(command[-3:])
        self.gone.append(gone)

    def calls(self, *names, app=False):
        """The calls of these programs so far, without those that ask uv where something is. With
        `app` each says last whether the helper application was there."""
        log = self.tmp / "tools.json"
        made = json.loads(log.read_text(encoding="utf-8")) if log.exists() else []
        return [call if app else call[:-1] for call in made
                if call[0] in names and call[-2] != "dir"]

    # What is set up

    def server_is_here(self, computers=()):
        """The records of a server with a job, an archive with one recording, a token, settings,
        and a log. Each of `computers` is paired with it. Returns the clients."""
        dirs = paths.prepare(self.dirs)
        store = Store(server_run.store_path(dirs))
        try:
            store.add_job("acme", "Acme Ltd")
            made = [store.pair(store.invite("acme"), name, "linux") for name in computers]
        finally:
            store.close()
        self.put(dirs.data / "jobs" / "acme" / "recordings" / "c_0123456789ab" / "20260314"
                 / ring.segment_name("v", T0), 5000)
        server_run.owner_token(dirs)
        files.write_json(dirs.config / "server.json", {"listen": "127.0.0.1:8760"})
        self.put(dirs.state / "server.log", 700)
        return made

    def paired(self, server="http://192.0.2.10:8760", client="c_0123456789ab", token=TOKEN):
        """This computer is paired since the day before `T0`, and its ring holds nothing yet."""
        dirs = paths.prepare(self.dirs)
        known = pairing.Pairing(server=server, client=client, token=token,
                                job={"slug": "acme", "name": "Acme Ltd"})
        pairing.save(dirs, known)
        begins(dirs, T0 - 86400)
        pairing.ring_dir(dirs).mkdir(parents=True, exist_ok=True)
        return known

    def recording(self, track="v", start=T0, where=None, size=2000):
        """A recording in the ring, or in the directory `where`. Returns its path."""
        path = (where or pairing.ring_dir(self.dirs)) / ring.segment_name(track, start)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(ring.CLUSTER + bytes(size - len(ring.CLUSTER)))
        os.utime(path, (ring.period_end(start),) * 2)
        return path

    def deleted_on_the_server(self, *recordings):
        """The server has told the recorder that the time of these recordings in the ring was
        deleted there, and another program has them open, so that the system removes none."""
        with mock.patch.object(files, "remove", side_effect=PermissionError(13, "is in use")):
            for path in recordings:
                self.assertFalse(deletions.remove_named(self.dirs, path.name))

    def bookkeeping(self, where=None):
        """What the recorder keeps beside the recordings. Returns the paths."""
        where = where or pairing.ring_dir(self.dirs)
        return [self.put(where / name) for name in uninstall.RING_FILES]

    def entry(self, role):
        """The role is started at login, and the entry started none now."""
        autostart._way(role).install(start=False, active=False)
        return autostart._way(role)

    def agent(self, home=None, profile=None):
        """A Hermes agent that has the plugin of this JobOS, set up to the end, with a scheduled
        job of the person's own beside the daily one. Returns its home."""
        home = home or self.agents
        dirs = paths.prepare(self.dirs)
        home.mkdir(parents=True, exist_ok=True)
        hermes.copy_plugin(home)
        told = {**hermes.own_files(dirs), "job": "acme", "server": "http://127.0.0.1:8760",
                "evening": "18:30"}
        (home / "settings.json").write_text(json.dumps({"plugins": {
            "enabled": ["another", "jobos"], "disabled": [],
            "entries": {"jobos": {"settings": told}}}}), encoding="utf-8")
        (home / "cron.json").write_text(json.dumps([EVENING, MINE]), encoding="utf-8")
        files.write_json(hermes.agents_file(dirs), [
            *hermes.known_agents(dirs), {"home": str(home), "profile": profile, "job": "acme"}])
        return home

    def enters(self, agent, job="acme"):
        """An AI agent has settings of its own, and this JobOS has entered a job there. Returns the
        file with the settings."""
        file = self.home / connect_support.FILES[agent]
        if not file.exists():
            file.parent.mkdir(parents=True, exist_ok=True)
            file.write_bytes(connect_support.SETTINGS[agent].encode("utf-8"))
        self.agent_commands.add(connect_support.COMMANDS.get(agent))
        connect.enter(paths.prepare(self.dirs), connect.of(connect.AGENTS[agent], job))
        return file

    def put(self, path, size=10):
        """A file of this size, with its directory. Returns its path."""
        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(b"\x01" * size)
        return path

    def neighbor(self, beside, name="mine.txt"):
        """A file of the person's in the same directory. `whole` tells later whether it is as it
        was. Returns its path."""
        path = Path(beside).parent / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(f"what I keep beside {Path(beside).name}\n", encoding="utf-8")
        return path

    def whole(self, *neighbors):
        for path in neighbors:
            self.assertTrue(path.is_file(), f"{path} is gone")
            self.assertRegex(path.read_text(encoding="utf-8"), r"\Awhat I keep beside .+\n\Z")

    def app(self, place, identifier="tech.jobos.recorder"):
        """A helper application of a Mac at `place`. Returns its place."""
        self.put(place / "Contents" / "MacOS" / "JobOS", 400)
        (place / "Contents" / "Info.plist").write_bytes(
            plistlib.dumps({"CFBundleIdentifier": identifier}))
        return place

    # The person at the keyboard

    def uninstall(self, *words, answers=None):
        """Run the command for a person who types these answers and then ends the input. With None
        nobody is there. An answer can be an exception that is raised in its place. Returns the
        status and what was printed. The questions are kept in `asked`."""
        self.asked, out, err = [], io.StringIO(), io.StringIO()
        left = list(answers or ())

        def answer(question):
            self.asked.append(question)
            given = left.pop(0) if left else EOFError()
            if isinstance(given, BaseException):
                raise given
            return given

        with mock.patch.object(Terminal, "interactive", return_value=answers is not None), \
                mock.patch("builtins.input", answer), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err), contextlib.chdir(self.here):
            status = cli.main(["uninstall", *words])
        return status, out.getvalue(), err.getvalue()

    def all_there(self):
        """Every file of the test's account and of what is around it, without the calls that the
        stand-in for `hermes` notes."""
        found = listing(self.home, self.temp, self.runtime, self.agents, self.prefix)
        del found[str(self.agents / "calls.json")]
        return found

    def recorder(self, dirs=None, minds=True, delivers=False, root=None):
        """A program that is the recorder of this home to every command: it holds the lock of the
        ring, says in its status which process it is, and ends when it is asked to. With `minds`
        at False it does not mind being asked. With `delivers` it makes a last pass over the ring
        first, as `jobos client` does. It ends with the test at the latest. `root` is the ring that
        it has claimed, where that is not the one that the settings name."""
        root = root or pairing.ring_dir(dirs or self.dirs)
        root.mkdir(parents=True, exist_ok=True)
        process = subprocess.Popen([sys.executable, "-c", RECORDER, str(root), str(minds),
                                    str(delivers)],
                                   stdout=subprocess.PIPE, cwd=Path(__file__).parent.parent)
        self.addCleanup(self.ended, process)
        self.assertEqual(process.stdout.readline().strip(), b"ready")
        return process

    @staticmethod
    def ended(process):
        if process.poll() is None:
            process.kill()
        process.wait()
        process.stdout.close()


RECORDER = '''
import contextlib, json, os, signal, sys, time
from jobos import paths
from jobos.client import run
from jobos.client.api import Refused, Unreachable
from jobos.client.recorder import supervisor
root, minds, delivers = sys.argv[1], sys.argv[2] == "True", sys.argv[3] == "True"
if not minds:
    signal.signal(signal.SIGTERM, signal.SIG_IGN)
def ends(*_):
    with contextlib.suppress(Unreachable, Refused, OSError):
        run.deliver_the_rest(paths.dirs())
    sys.exit()
if delivers:
    signal.signal(signal.SIGTERM, ends)
held = supervisor.claim(root)
with open(os.path.join(root, "status.json"), "w") as out:
    json.dump({"pid": os.getpid(), "started": supervisor.process_start(os.getpid()),
               "written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
               "video": {"state": "running"}, "audio": {"state": "running"}}, out)
print("ready", flush=True)
until = time.monotonic() + 120
while time.monotonic() < until:
    time.sleep(0.05)
'''
