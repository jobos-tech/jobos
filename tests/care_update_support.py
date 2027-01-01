"""A computer for the tests of `jobos update`: an account in a temporary directory, whose service
manager and whose two roles are stand-ins in this process.

`jobos.autostart` asks every tool of the system through one function, `_ask`, and here the
stand-in answers it. It knows the units of systemd and the agents of launchd that the account's
files describe, and a role that it starts or ends is one of the stand-ins for a server and a
recorder: what such a role writes about itself is written to its file, and whether it runs is
answered from here. The registry of Windows is the stand-in of `tests.test_autostart`. No program
of this computer's own service manager is ever started, and neither is a real server or a real
recorder.
"""

import contextlib
import io
import os
import plistlib
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest import mock

from jobos import about, autostart, cli, files, hermes, paths, update
from jobos.client import icon, pairing, screens_cli, told
from jobos.client.recorder import macos, macos_build, windows
from jobos.server import run, running, store
from tests import tasks_before
from tests.test_autostart import RUN, Registry

OLD, NEW = "0.0.1 (4b066ec)", "0.0.1 (a27b6a9)"
"""The JobOS before an update and the one after it, as `jobos --version` gives them."""

SYSTEMS = ("linux", "darwin", "win32")

PIDS = {"server": 5_004_711, "client": 5_004_712}
"""The process that each role writes down as its own. No system gives so high a number, and one that
is the number of the tests' own process would make this command a part of that role."""


class Computer(unittest.TestCase):
    """The account, with JobOS installed as a tool of uv's and nothing running.

    `events` is what was done to the roles and their entries, in its order. `refuses` names what
    the service manager refuses, a verb of its tool or a verb with a role, with the words that it
    has for it. A role in `deaf` does not end when it is told to, one in `falls` ends right after
    its start, and one in `slow` is started and does not say yet that it runs. `now` is the clock:
    a role takes two seconds to end and three to start. JobOS has no icon on this computer, also
    where it is a Mac: `tests.test_icon_update` gives it one.
    """

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name).resolve()
        self.home, self.bin = self.tmp / "account", self.tmp / "bin"
        self.tool = self.home / "uv tools" / "jobos"
        scripts = self.tool / "Scripts"
        for directory in (self.bin, scripts):
            directory.mkdir(parents=True)
        (self.tool / "uv-receipt.toml").write_text("[tool]\n", encoding="utf-8")
        for name in ("python.exe", "pythonw.exe"):
            (scripts / name).write_text("a stand-in for the program", encoding="utf-8")
        self.python = str(scripts / "python.exe")
        self.system = "linux"
        self.installed = OLD
        self.roles, self.loaded, self.enabled = {}, set(), set()
        self.events, self.refuses = [], {}
        self.deaf, self.falls, self.slow = set(), set(), set()
        self.now = 1_000_000.0
        self.hermes = None
        self.registry = Registry()
        account = {
            "HOME": str(self.home), "USERPROFILE": str(self.home),
            "LOCALAPPDATA": str(self.home / "AppData" / "Local"),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_DATA_HOME": str(self.home / ".local" / "share"),
            "XDG_STATE_HOME": str(self.home / ".local" / "state"), "PATH": str(self.bin)}
        for patch in (mock.patch.dict(os.environ, account),
                      mock.patch.object(autostart, "_system", lambda: self.system),
                      mock.patch.object(autostart, "_python", lambda: self.python),
                      mock.patch.object(autostart, "_uid", lambda: 4242),
                      mock.patch.object(autostart, "_ask", self.manager),
                      mock.patch.object(autostart, "_winreg", lambda: self.registry),
                      mock.patch.object(autostart, "_detached", self.detached),
                      mock.patch.object(autostart, "POLL_SECONDS", 0.001),
                      mock.patch.object(autostart, "STARTED_SECONDS", 0.05),
                      mock.patch.object(autostart, "runs", lambda role: role in self.roles),
                      mock.patch.object(running, "stop", self.stop_server),
                      mock.patch.object(windows, "request_stop", self.stop_recorder),
                      mock.patch.object(macos, "app_dirs", lambda: (
                          self.home / "Applications", self.tmp / "Applications")),
                      mock.patch.object(macos_build, "_system", lambda: self.system),
                      mock.patch.object(hermes, "program", lambda: self.hermes),
                      # The system runs its gateway. What is said where it does not is in
                      # `tests/test_gateway_restart_named.py`.
                      mock.patch.object(hermes, "in_its_terminal", lambda: ""),
                      mock.patch.object(about, "version", lambda: self.installed),
                      mock.patch.object(update, "_now", lambda: self.now),
                      mock.patch.object(update, "program", self.program),
                      mock.patch.object(update, "_environment", lambda: self.tool),
                      mock.patch.object(update, "_programs", self.programs),
                      mock.patch.object(screens_cli, "every_screen", lambda settings: []),
                      # What is recorded is told in `tests/test_told_update.py`. The computer on
                      # which the tests run is not asked for it.
                      mock.patch.object(told, "now", lambda dirs: told.Now([], [], [])),
                      mock.patch.dict(icon._FACES, clear=True)):
            patch.start()
            self.addCleanup(patch.stop)
        for name in ("JOBOS_HOME", "XDG_BIN_HOME"):
            os.environ.pop(name, None)
        self.dirs = paths.prepare(paths.dirs())
        self.uv = [str(self.bin / "uv")]
        self.others = []
        self.starter = 50

    # What a test sets up.

    def on(self, system):
        """Go on as a computer of this system. The directories of an account differ from one
        system to another, and `paths` reads the real one, so only the tools change."""
        self.system = system
        return self.subTest(system)

    def entry(self, role, text=None, switched_on=True):
        """The entry of a role as this JobOS writes it, or with `text` as an older one did."""
        way = autostart._way(role)
        if self.system == "win32":
            self.registry.keys.setdefault(RUN, {})[way.name] = (
                text or autostart._windows_line(way.words()))
            return
        written = text.encode() if text else (
            way.definition() if self.system == "darwin" else way.text().encode())
        files.write_atomic(way.path, written)
        if switched_on:
            self.enabled.add(role)

    def written(self, role):
        """The entry of a role as it stands: the text of its file or its value; None without."""
        way = autostart._way(role)
        if self.system == "win32":
            return way.value()
        return way.path.read_bytes() if way.path.exists() else None

    def starts(self, role, by="entry", jobos=None):
        """The role runs from now on, of the JobOS `jobos` or else of the installed one, started
        by its entry or by `hand`."""
        self.roles[role] = by
        if by == "entry":
            self.loaded.add(role)
        files.write_json(self.told_by(role), {
            "pid": PIDS[role], "jobos": jobos or self.installed,
            "video": {"state": "running"}, "audio": {"state": "running"}})
        note = self.dirs.state / f"{role}.log.pid"
        if self.system == "win32" and by == "entry":
            files.write_atomic(note, f"{PIDS[role]}\n")
        else:
            files.remove(note)

    def ends(self, role):
        self.roles.pop(role, None)

    def forget(self):
        """The account again without a role, an entry and a journal."""
        for role in autostart.ROLES:
            self.ends(role)
            if self.system != "win32":
                files.remove(autostart._way(role).path)
        self.registry.keys.clear()
        for known in (self.loaded, self.enabled, self.events, self.refuses, self.deaf,
                      self.falls, self.slow):
            known.clear()
        files.remove(update.journal_file(self.dirs))
        self.installed = OLD

    def records(self, form=store.SCHEMA):
        """The server's records, in this form and with a job in them."""
        path = run.store_path(self.dirs)
        kept = store.Store(path)
        kept.add_job("acme", "Acme Ltd")
        kept.close()
        with contextlib.closing(sqlite3.connect(path)) as raw, raw:
            raw.execute("UPDATE meta SET value = ? WHERE key = 'schema'", (str(form),))
            if form < tasks_before.SOUND_STEP:
                raw.execute(tasks_before.SOUND)
            if form < tasks_before.STEP:
                for change in tasks_before.ALL:
                    raw.execute(change)
            if form < 10:
                for table in ("download_recordings", "downloads"):
                    raw.execute(f"DROP TABLE {table}")
                raw.execute("ALTER TABLE deletions DROP COLUMN downloads")
            if form < 4:
                for table in ("deletion_work", "deleted", "deletions"):
                    raw.execute(f"DROP TABLE {table}")
            if form < 7:
                raw.execute("DROP TABLE heard")
                raw.execute("ALTER TABLE meetings DROP COLUMN anew_at")
            if form < 6:
                for column in ("open", "over_at"):
                    raw.execute(f"ALTER TABLE meetings DROP COLUMN {column}")
            if form < 9:
                raw.execute("DROP TABLE handouts")
                raw.execute("ALTER TABLE notes DROP COLUMN wording")
        return path

    def told_by(self, role):
        """The file in which a role says what it is."""
        return (running.state_file(self.dirs) if role == "server"
                else self.dirs.state / "front" / "icon.json" if role == "icon"
                else pairing.ring_dir(self.dirs) / "status.json")

    def set_up(self, by="entry", jobos=OLD, entry=True):
        """Both roles run, each with its entry where `entry` says so."""
        for role in autostart.ROLES:
            if entry:
                self.entry(role)
            self.starts(role, by, jobos)

    def journal(self):
        return files.read_json(update.journal_file(self.dirs))

    def standing(self):
        """Everything of the account that an update could change: its files with what they hold,
        the registry, the roles that run, and what the service manager was told."""
        held = {str(path.relative_to(self.home)): path.read_bytes()
                for path in sorted(self.home.rglob("*")) if path.is_file()}
        return held, dict(self.registry.keys.get(RUN, {})), dict(self.roles), list(self.events)

    # The stand-ins.

    def program(self, name, path=None):
        return {"uv": self.uv}.get(name)

    def programs(self):
        """The processes of a Windows as the tested code lists them: this command, the roles
        that run, each under the launcher that uv puts into the tool's directory, and what a
        test adds. The process `starter` has started the roles."""
        launcher, real = str(self.tool / "Scripts" / "pythonw.exe"), str(self.tmp / "python.exe")
        found = [(4, 0, None), (50, 4, str(self.tmp / "explorer.exe")),
                 (60, 50, str(self.bin / "jobos.exe")), (61, 60, self.python),
                 (os.getpid(), 61, real)]
        for role in self.roles:
            pid = PIDS[role]
            found += [(pid + 1000, self.starter, launcher), (pid, pid + 1000, real),
                      (pid + 2000, pid, launcher), (pid + 3000, pid + 2000, real)]
        return found + self.others

    def answer(self, code, said="", complaint=""):
        return subprocess.CompletedProcess([], code, said, complaint)

    def manager(self, name, *words):
        """What `systemctl --user` and `launchctl` answer. The unit or the agent is told by the
        role that its name holds."""
        verb = words[1] if name == "systemctl" else words[0]
        role = next((one for one in ("server", "icon") if one in Path(words[-1]).name), "client")
        refused = self.refuses.get((verb, role)) or self.refuses.get(verb)
        if refused:
            return self.answer(1, complaint=refused)
        mine = self.roles.get(role) == "entry" or role in self.slow
        if name == "systemctl":
            if verb == "is-active":
                return self.answer(0 if mine else 3)
            if verb == "is-enabled":
                return self.answer(0 if role in self.enabled else 1)
            if verb == "show":
                return self.answer(0, str(PIDS["server"]) if mine else "0")
            if verb == "daemon-reload":
                self.events.append("reload")
            elif verb == "stop":
                self.end_by_entry(role)
            elif verb == "restart":
                self.start_by_entry(role)
            elif verb in ("enable", "disable"):
                self.events.append(f"{verb} {role}")
                self.enabled.add(role) if verb == "enable" else self.enabled.discard(role)
            return self.answer(0)
        if verb == "agent":         # asked of the helper application, which asks macOS
            return self.answer(0, "on\n" if role in self.enabled else "off\n")
        if verb == "print":
            if role not in self.loaded:
                return self.answer(113, complaint="Could not find service")
            return self.answer(0, f"\tstate = running\n\tpid = {PIDS['server']}\n" if mine else
                               "\tstate = not running\n")
        if verb == "bootout":
            self.loaded.discard(role)
            self.end_by_entry(role)
        elif verb == "bootstrap":
            label = plistlib.loads(Path(words[2]).read_bytes())["Label"]
            self.assertIn(role, label)
            self.assertNotIn(role, self.loaded, "launchd refuses an agent that it has loaded")
            self.start_by_entry(role)
        return self.answer(0)

    def end(self, role):
        self.events.append(f"end {role}")
        self.now += 2
        if role not in self.deaf:
            self.ends(role)

    def end_by_entry(self, role):
        if self.roles.get(role) == "entry":
            self.end(role)

    def start_by_entry(self, role):
        self.events.append(f"start {role}")
        self.now += 3
        self.loaded.add(role)
        if role not in self.falls | self.slow:
            self.starts(role)

    def detached(self, words):
        self.start_by_entry(words[-2])
        return mock.Mock(poll=lambda: 1 if words[-2] in self.falls else None)

    def stop_server(self, dirs):
        if "server" not in self.roles:
            return None
        self.end("server")
        return "server" not in self.roles

    def stop_recorder(self, ring):
        """As a recorder on Windows is asked to end, again and again until it has."""
        if "client" not in self.roles:
            return False
        self.end("client")
        return True

    # Running the command.

    def run_command(self, *words):
        """`jobos update` with these words. Returns its status, its output and its errors."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.tmp), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = cli.main(["update", *words])
        return code, out.getvalue(), err.getvalue()
