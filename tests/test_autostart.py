"""`jobos server|client autostart on|off|status`, with stand-ins for each system's own tools.

No test here reaches a real service manager. The programs that a way of starting at login
calls are one stand-in script in a temporary directory, and that directory is the whole `PATH`
while a test runs. The registry of Windows is a stand-in object, and nothing is started. The
account's home and JobOS's directories are temporary too.
"""

import contextlib
import hashlib
import io
import json
import os
import plistlib
import shutil
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import autostart, cli, files, paths
from jobos.client import cli as client_cli
from jobos.client import describe, icon, pairing
from jobos.client.recorder import macos, supervisor, windows
from jobos.server import run, running

PYTHON = sys.executable

FAKE = r'''"""A stand-in for `systemctl`, `loginctl` and `launchctl`: the first argument says which.

What a service manager would remember is kept in `manager.json` in the directory that
FAKE_ROOT names: every call, the units that are enabled, those that are active, the unit
files that were there at each reload, and the agents that are loaded. FAKE_FAILS names a verb
that is refused, FAKE_NO_MANAGER makes `systemctl --user` fail as it does in a login without
a user manager, FAKE_LINGER is what `loginctl` answers, and with FAKE_BOOTOUT at `slow` an
agent is still loaded for a moment after `launchctl` was told to end it. FAKE_PROCESS is what
became of the process of a role that was started: it is `alive`, the tool says `nothing` of it
or gives `a refusal`, it `ended well`, and otherwise it has failed, as nothing is started here.
"""
import json
import os
import plistlib
import sys
from pathlib import Path

root = Path(os.environ["FAKE_ROOT"])
tool, words = sys.argv[1], sys.argv[2:]
store = root / "manager.json"
kept = {"calls": [], "enabled": [], "active": [], "reloads": [], "loaded": [], "leaving": []}
if store.exists():
    kept = json.loads(store.read_text())
kept["calls"].append([tool] + words)


def done(code=0, said="", complaint=""):
    store.write_text(json.dumps(kept))
    if said:
        print(said)
    if complaint:
        print(complaint, file=sys.stderr)
    sys.exit(code)


def put(names, name, there):
    if there and name not in names:
        names.append(name)
    if not there and name in names:
        names.remove(name)


fails = os.environ.get("FAKE_FAILS", "")
process = os.environ.get("FAKE_PROCESS", "ended")
if tool == "systemctl":
    if words[:1] != ["--user"]:
        done(1, complaint="the stand-in serves the user manager only")
    if os.environ.get("FAKE_NO_MANAGER"):
        done(1, complaint="Failed to connect to bus: No medium found")
    verb, unit = words[1], words[-1]
    if verb == fails:
        done(1, said="a line of noise", complaint=f"Failed to {verb} unit: Access denied")
    config = os.environ.get("XDG_CONFIG_HOME", "")
    config = Path(config) if os.path.isabs(config) else Path.home() / ".config"
    units = config / "systemd" / "user"
    if verb == "show-environment":
        # A line as systemd prints it, `PATH=/a:/b`. Without one the manager tells no `PATH`.
        done(0, "\n".join(filter(None, ["LANG=C", os.environ.get("FAKE_PATH")])))
    if verb == "daemon-reload":
        kept["reloads"].append(sorted(path.name for path in units.glob("*.service")))
        done()
    if verb in ("enable", "restart") and not (units / unit).is_file():
        done(1, complaint=f"Failed to {verb} unit: Unit file {unit} does not exist.")
    if verb in ("enable", "disable"):
        put(kept["enabled"], unit, verb == "enable")
        if "--now" in words:
            put(kept["active"], unit, verb == "enable")
        done()
    if verb in ("restart", "stop"):
        put(kept["active"], unit, verb == "restart")
        done()
    if verb == "is-enabled":
        done(0 if unit in kept["enabled"] else 1,
             "enabled" if unit in kept["enabled"] else "disabled")
    if verb == "is-active":
        done(0 if unit in kept["active"] else 3,
             "active" if unit in kept["active"] else "inactive")
    if verb == "show":
        if process == "a refusal":
            done(1, complaint="Failed to get properties: Transport endpoint is not connected")
        number = {"alive": "4711", "nothing": ""}.get(process, "0")
        if "--value" in words:
            done(0, number)
        result = "success" if process in ("alive", "ended well") else "exit-code"
        done(0, f"MainPID={number}\nResult={result}" if number else "")
    done(2, complaint=f"Unknown command verb {verb}.")
if tool == "loginctl":
    linger = os.environ.get("FAKE_LINGER", "no")
    if linger == "unknown":
        done(1, complaint="Failed to get user: No such process")
    done(0, linger)
if tool == "launchctl":
    verb = words[0]
    if verb == fails:
        done(5, complaint=f"{verb.capitalize()} failed: 5: Input/output error")
    label = words[1].rpartition("/")[2]
    if verb == "print":
        if label in kept["leaving"]:
            # Still there for this one question: its program was closing its files.
            put(kept["leaving"], label, False)
            put(kept["loaded"], label, False)
            done(0, f"{words[1]} = running")
        if label in kept["loaded"]:
            if process == "a refusal":
                done(5, complaint="Print failed: 5: Input/output error")
            said = {"alive": "\tstate = running\n\n\tpid = 4711\n", "nothing": "",
                    "ended well": "\tstate = not running\n\n\tlast exit code = 0\n"}.get(
                process, "\tstate = spawn scheduled\n\n\tlast exit code = 1\n")
            done(0, f"{words[1]} = {{\n\tactive count = 1\n{said}}}")
        done(113, complaint=f"Could not find service \"{label}\" in domain for user gui")
    if verb == "bootstrap":
        agent = plistlib.loads(Path(words[2]).read_bytes())
        label, log = agent["Label"], Path(agent["StandardOutPath"])
        if label in kept["loaded"]:
            done(5, complaint="Bootstrap failed: 5: Input/output error")
        os.umask(0o022)         # that of launchd, which makes the log and no directory for it
        if log.parent.is_dir():
            log.open("a").close()
        put(kept["loaded"], label, True)
        done()
    if verb == "bootout":
        if label not in kept["loaded"]:
            done(3, complaint="Boot-out failed: 3: No such process")
        if os.environ.get("FAKE_BOOTOUT") == "slow":
            put(kept["leaving"], label, True)
            done(36, complaint="Boot-out failed: 36: Operation now in progress")
        put(kept["loaded"], label, False)
        done()
    done(64, complaint=f"Unrecognized subcommand: {verb}")
done(2, complaint=f"no stand-in for {tool}")
'''

QUESTIONS = {"show-environment", "is-enabled", "is-active", "show", "show-user", "print"}
"""The words of a call that only asks. Every other call changes something."""


class Fixture(unittest.TestCase):
    """An account in a temporary directory, whose system tools are the stand-in.

    `SYSTEM` is what the tested code is told the platform is, so that every way of starting at
    login is tested on every system the tests run on.
    """

    SYSTEM = "linux"
    TOOLS = ("systemctl", "loginctl")

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.bin = self.tmp / "bin"
        self.bin.mkdir()
        self.ffmpeg()
        self.fake = self.bin / "fake.py"
        self.fake.write_text(FAKE, encoding="utf-8")
        self.tools = set(self.TOOLS)
        # Where a process's start is read through `ps`, the code that looks for a running
        # recorder needs that program. It is linked into the test's `PATH`, which still holds
        # nothing else of the system.
        ps = shutil.which("ps")
        if ps and os.name == "posix":
            os.symlink(ps, self.bin / "ps")
        self.home = self.tmp / "account"
        self.home.mkdir()
        self.python = "/opt/py/bin/python3"
        account = {
            "HOME": str(self.home), "USERPROFILE": str(self.home),
            "LOCALAPPDATA": str(self.home / "AppData" / "Local"),
            "XDG_CONFIG_HOME": str(self.home / ".config"),
            "XDG_DATA_HOME": str(self.home / ".local" / "share"),
            "XDG_STATE_HOME": str(self.home / ".local" / "state"),
            "PATH": str(self.bin), "FAKE_ROOT": str(self.tmp),
        }
        for patch in (mock.patch.dict(os.environ, account),
                      mock.patch.object(autostart, "_system", lambda: self.SYSTEM),
                      mock.patch.object(autostart, "_python", lambda: self.python),
                      mock.patch.object(autostart, "_uid", lambda: 4242),
                      mock.patch.object(autostart, "program", self.program),
                      # Nothing is started here, so no role would ever say that it runs.
                      # A role that `on` starts is taken to have come up.
                      mock.patch.object(autostart, "_came_up", lambda role: True),
                      # The icon, which comes and goes with the recorder's entry, has tests of
                      # its own (`tests/test_icon_autostart.py`).
                      mock.patch.dict(icon._FACES, clear=True)):
            patch.start()
            self.addCleanup(patch.stop)
        for name in ("JOBOS_HOME", "HERMES_HOME", "FAKE_FAILS", "FAKE_NO_MANAGER", "FAKE_LINGER",
                     "FAKE_BOOTOUT", "FAKE_PROCESS", "FAKE_PATH"):
            os.environ.pop(name, None)

    def ffmpeg(self):
        """Put a program called ffmpeg on this test's `PATH`, without which `on` starts no
        role that would have to find it there."""
        program = self.bin / ("ffmpeg.exe" if os.name == "nt" else "ffmpeg")
        program.write_text("", encoding="utf-8")
        program.chmod(0o755)
        return program

    def program(self, name):
        """The stand-in for a system tool, where this test's `PATH` has that tool."""
        return [PYTHON, str(self.fake), name] if name in self.tools else None

    def assertStartedByItsEntry(self, role):
        """The command that a person is told for a role that does not run: that of its entry for as
        long as one is there, and before and after it the one that fills a terminal."""
        by_hand, by_entry = f"jobos {role} run", f"jobos {role} autostart on"
        self.assertEqual((autostart.has_entry(role), autostart.start_with(role)), (False, by_hand))
        autostart.on(role)
        self.assertEqual((autostart.has_entry(role), autostart.start_with(role)), (True, by_entry))
        autostart.off(role)
        self.assertEqual(autostart.start_with(role), by_hand)

    def copy(self, home):
        """A second, separate copy of JobOS on the account, for as long as the block runs."""
        return mock.patch.dict(os.environ, {"JOBOS_HOME": str(home)})

    def manager(self):
        """What the stand-in remembers; None when no tool was called at all."""
        store = self.tmp / "manager.json"
        return json.loads(store.read_text()) if store.exists() else None

    def changes(self):
        """The calls so far that change something, in their order."""
        return [call for call in (self.manager() or {"calls": []})["calls"]
                if not QUESTIONS & set(call)]

    def tool(self, *words):
        """Call the stand-in as a person would call the system's tool by hand."""
        subprocess.run([PYTHON, str(self.fake), *words], check=True, capture_output=True)

    def run_command(self, *words):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.chdir(self.tmp), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = cli.main(list(words))
        return code, out.getvalue(), err.getvalue()

    def without_a_terminal(self, role):
        """Have the role that runs for this copy be one that was started without a terminal,
        which is how an entry starts it on Windows. Such a role notes the number of its
        process beside its log; here that process is the test run, as in the other stand-ins
        for a running role."""
        log = paths.prepare(paths.dirs()).state / f"{role}.log"
        log.with_name(f"{role}.log.pid").write_text(f"{os.getpid()}\n", encoding="utf-8")

    def recorder_runs(self, **more):
        """What a recorder that runs for this copy has written of itself a moment ago. Its
        process is the test run, and nothing started it without a terminal: it stands for a
        recorder that a person started by hand."""
        root = pairing.ring_dir(paths.dirs())
        root.mkdir(parents=True, exist_ok=True)
        status = {"written_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
                  "video": {"state": "running"}, "audio": {"state": "running"},
                  "pid": os.getpid(), "started": supervisor.process_start(os.getpid())}
        status.update(more)
        files.write_json(root / "status.json", status)

    def server_runs(self):
        """A real server for this copy on a free port, as a person starts one in a terminal.
        `running.stop` ends it; so does the end of the test."""
        dirs = paths.prepare(paths.dirs())
        stop, ready = threading.Event(), threading.Event()
        thread = threading.Thread(target=run.serve, args=(dirs,), kwargs={
            "listen": "127.0.0.1:0", "stop": stop, "ready": ready})
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(stop.set)
        self.assertTrue(ready.wait(10))
        return thread


UNIT = """[Unit]
Description=JobOS {noun}

[Service]
ExecStart={command}
Restart=on-failure
RestartSec=10
{more}# The stop signal goes to the main process alone, which ends what it started itself and
# closes its recordings. It has a minute for that.
KillMode=mixed
TimeoutStopSec=60
# Where the memory runs out and Linux ends one of the programs that this one has started, the
# others go on.
OOMPolicy=continue

[Install]
WantedBy=default.target
"""

LONGER = "RestartSteps=5\nRestartMaxDelaySec=300\n"
"""What the server's unit holds beside the two keys about a failed start, and the recorder's
does not."""

NOT_AGAIN = ("# A recorder that refuses its settings ends with this status, and would refuse them "
             "again.\nRestartPreventExitStatus=78\n")
"""What the recorder's unit holds there, and the server's does not."""

SERVER, CLIENT = "jobos-server.service", "jobos-client.service"
RELOAD = ["systemctl", "--user", "daemon-reload"]


def systemctl(*words):
    return ["systemctl", "--user", *words]


class Systemd(Fixture):
    """Linux: a systemd user unit."""

    def unit(self, name):
        return self.home / ".config" / "systemd" / "user" / name

    def starts_again(self, name):
        """The lines of a unit that say when systemd starts its program again."""
        return [line for line in self.unit(name).read_text(encoding="utf-8").splitlines()
                if line.startswith("Restart")]

    def test_on_writes_the_unit_reloads_and_enables_it_with_a_start(self):
        said = autostart.on("client")
        self.assertEqual(self.unit(CLIENT).read_text(encoding="utf-8"), UNIT.format(
            noun="recorder", more=NOT_AGAIN,
            command="/usr/bin/env /opt/py/bin/python3 -P -m jobos client run"))
        self.assertEqual(self.changes(), [RELOAD, systemctl("enable", CLIENT),
                                          systemctl("restart", CLIENT)])
        found = self.manager()
        self.assertEqual(found["reloads"], [[CLIENT]], "the unit was there when systemd looked")
        self.assertEqual((found["enabled"], found["active"]), ([CLIENT], [CLIENT]))
        self.assertIn("The systemd user unit jobos-client.service is installed", said)
        self.assertIn("the recorder starts when you log in", said)
        self.assertIn("was started now", said)
        self.assertNotIn("loginctl", said, "a recorder has no use for an account that lingers")
        self.assertNotIn(["loginctl"], [call[:1] for call in found["calls"]])

    def test_the_servers_unit_runs_the_server(self):
        autostart.on("server")
        self.assertEqual(self.unit(SERVER).read_text(encoding="utf-8"), UNIT.format(
            noun="server", more=LONGER,
            command="/usr/bin/env /opt/py/bin/python3 -P -m jobos server run"))
        self.assertFalse(self.unit(CLIENT).exists())

    def test_only_the_server_is_started_again_more_seldom_after_each_failed_start(self):
        """A server that cannot start as it is set up would otherwise be started every ten
        seconds for as long as the person is logged in. A recorder that failed has to come
        back at once, every time."""
        for role in autostart.ROLES:
            autostart.on(role)
        self.assertEqual(self.starts_again(SERVER), [
            "Restart=on-failure", "RestartSec=10", "RestartSteps=5", "RestartMaxDelaySec=300"])
        self.assertEqual(self.starts_again(CLIENT), [
            "Restart=on-failure", "RestartSec=10", "RestartPreventExitStatus=78"])

    def test_on_says_that_the_server_stops_at_logout_unless_the_account_lingers(self):
        said = autostart.on("server")
        self.assertIn(["loginctl", "show-user", "4242", "-p", "Linger", "--value"],
                      self.manager()["calls"])
        self.assertIn("stops when you log out", said)
        self.assertIn("`loginctl enable-linger`", said)
        self.assertFalse([call for call in self.manager()["calls"] if "enable-linger" in call],
                         "lingering is the person's to turn on")
        for answer in ("yes", "unknown"):
            with self.subTest(answer), mock.patch.dict(os.environ, {"FAKE_LINGER": answer}):
                self.assertNotIn("linger", autostart.on("server"))
        self.tools.discard("loginctl")
        self.assertNotIn("linger", autostart.on("server"), "without loginctl nothing is known")

    def test_on_a_second_time_changes_nothing_and_says_that_the_entry_is_there(self):
        autostart.on("client")
        self.recorder_runs()
        os.utime(self.unit(CLIENT), (1, 1))
        before = self.changes()
        said = autostart.on("client")
        self.assertEqual(self.changes(), before)
        self.assertEqual(self.unit(CLIENT).stat().st_mtime, 1, "the unit was written again")
        self.assertIn("jobos-client.service is already installed", said)
        self.assertIn("Nothing was changed", said)

    def test_on_again_before_the_recorder_says_that_it_runs_starts_it_anew(self):
        """A recorder takes a moment to say that it runs. systemd calls its unit active by
        then, as it does a unit whose process is still ending, so that word does not keep a
        second `on` from starting the recorder."""
        autostart.on("client")
        autostart.on("client")
        self.assertEqual(self.changes(), [RELOAD, systemctl("enable", CLIENT),
                                          systemctl("restart", CLIENT),
                                          systemctl("enable", CLIENT),
                                          systemctl("restart", CLIENT)])

    def test_the_unit_is_where_systemd_looks_for_the_accounts_units(self):
        elsewhere = self.tmp / "elsewhere"
        with mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": str(elsewhere)}):
            autostart.on("client")
        self.assertTrue((elsewhere / "systemd" / "user" / CLIENT).is_file())
        # A relative path in that variable does not count, by the variable's own rules.
        with contextlib.chdir(self.tmp), \
                mock.patch.dict(os.environ, {"XDG_CONFIG_HOME": "relative"}):
            autostart.on("server")
        self.assertTrue(self.unit(SERVER).is_file())
        self.assertFalse((self.tmp / "relative").exists())
        with mock.patch.dict(os.environ):
            del os.environ["XDG_CONFIG_HOME"]
            autostart.on("client")
        self.assertTrue(self.unit(CLIENT).is_file())

    def test_off_stops_the_unit_removes_it_and_reloads(self):
        autostart.on("client")
        self.recorder_runs()        # as the unit's recorder would say of itself
        said = autostart.off("client")
        self.assertFalse(self.unit(CLIENT).exists())
        self.assertEqual(self.changes()[3:], [systemctl("disable", "--now", CLIENT), RELOAD])
        found = self.manager()
        self.assertEqual(found["reloads"][-1], [], "the file was gone when systemd looked")
        self.assertEqual((found["enabled"], found["active"]), ([], []))
        self.assertIn("jobos-client.service is removed", said)
        self.assertIn("no longer starts when you log in", said)
        self.assertIn("What the entry had started is stopped", said)
        self.assertNotIn("by hand", said)

    def test_off_says_of_no_role_that_it_was_left_alone_when_none_runs(self):
        autostart.on("client")
        self.tool("systemctl", "--user", "stop", CLIENT)
        said = autostart.off("client")
        self.assertIn("jobos-client.service is removed", said)
        self.assertNotIn("by hand", said)

    def test_off_with_nothing_installed_says_so_and_is_no_failure(self):
        self.tools.clear()
        code, out, err = self.run_command("server", "autostart", "off")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("jobos-server.service is not installed", out)
        self.assertIsNone(self.manager(), "there was nothing to ask a tool for")

    def test_a_second_copy_has_a_unit_of_its_own_that_passes_its_home_on(self):
        first = self.tmp / "first copy"
        digest = hashlib.sha256(str(first).encode("utf-8")).hexdigest()[:8]
        named = f"jobos-{digest}-server.service"
        with self.copy(first):
            said = autostart.on("server")
            self.assertEqual(autostart.status("server")["how"], f"the systemd user unit {named}")
        self.assertIn(named, said)
        quoted = '"' + str(first).replace("\\", "\\\\") + '"'
        self.assertIn(f"ExecStart=/usr/bin/env /opt/py/bin/python3 -P -m jobos --home {quoted} "
                      "server run\n", self.unit(named).read_text(encoding="utf-8"))
        self.assertFalse(self.unit(SERVER).exists(), "the copy without a home of its own")
        self.assertEqual(self.changes()[-2:], [systemctl("enable", named),
                                               systemctl("restart", named)])

    def test_the_home_option_names_the_copy_as_the_variable_does(self):
        first = self.tmp / "first copy"
        digest = hashlib.sha256(str(first).encode("utf-8")).hexdigest()[:8]
        with mock.patch.dict(os.environ):
            code, out, _ = self.run_command("--home", str(first), "client", "autostart", "on")
        self.assertEqual(code, 0)
        self.assertTrue(self.unit(f"jobos-{digest}-client.service").exists())
        with mock.patch.dict(os.environ):
            _, out, _ = self.run_command("--home", str(first), "client", "autostart", "status")
        self.assertIn(f"jobos-{digest}-client.service is installed", out)

    def test_a_relative_home_is_passed_on_as_the_directory_it_names(self):
        with contextlib.chdir(self.tmp), self.copy("relative copy"):
            absolute = str(Path("relative copy").absolute())
            autostart.on("client")
        digest = hashlib.sha256(absolute.encode("utf-8")).hexdigest()[:8]
        quoted = '"' + absolute.replace("\\", "\\\\") + '"'
        self.assertIn(f" --home {quoted} client run\n",
                      self.unit(f"jobos-{digest}-client.service").read_text(encoding="utf-8"))

    def test_two_copies_leave_each_others_units_alone(self):
        first, second = self.tmp / "first", self.tmp / "second"
        units = {}
        for home in (first, second):
            digest = hashlib.sha256(str(home).encode("utf-8")).hexdigest()[:8]
            units[home] = f"jobos-{digest}-server.service"
            with self.copy(home):
                autostart.on("server")
        autostart.on("server")
        self.assertEqual(sorted(self.manager()["enabled"]), sorted([SERVER, *units.values()]))

        with self.copy(second):
            self.assertIn("is removed", autostart.off("server"))
            self.assertIn("is not installed", autostart.off("server"))
        self.assertFalse(self.unit(units[second]).exists())
        self.assertTrue(self.unit(units[first]).exists())
        self.assertTrue(self.unit(SERVER).exists())
        found = self.manager()
        self.assertEqual(sorted(found["enabled"]), sorted([SERVER, units[first]]))
        self.assertEqual(sorted(found["active"]), sorted([SERVER, units[first]]))

        autostart.off("server")
        self.assertEqual(self.manager()["active"], [units[first]])
        with self.copy(first):
            self.assertTrue(autostart.status("server")["installed"])
        self.assertFalse(autostart.status("server")["installed"])

    def test_the_command_is_quoted_as_systemd_reads_a_command(self):
        self.python = '/opt/my tools/100%/the "new" one/python'
        autostart.on("client")
        lines = self.unit(CLIENT).read_text(encoding="utf-8").splitlines()
        self.assertIn(r'ExecStart=/usr/bin/env "/opt/my tools/100%%/the \"new\" one/python" -P '
                      '-m jobos client run',
                      lines)

    @unittest.skipUnless(os.path.exists("/usr/bin/env"), "starts a program through `env`")
    def test_the_units_command_starts_the_python_whatever_signs_its_path_holds(self):
        """systemd takes a program by its path only without the first three signs, and `env` takes
        a word with an equals sign for a variable. So the one stands before the Python in every
        unit but in that of a path with the other's sign."""
        for sign in ("'", '"', "\\", " ", "%", "$", ";", "é", "="):
            with self.subTest(sign):
                program = self.tmp / f"a{sign}b" / "python"
                program.parent.mkdir()
                program.write_text('#!/bin/sh\nprintf "%s\\n" "$0" "$@"\n', encoding="utf-8")
                program.chmod(0o755)
                self.python = str(program)
                words = autostart._Systemd("client").words()
                self.assertEqual(words[0], self.python if sign == "=" else "/usr/bin/env")
                said = subprocess.run(words, capture_output=True, encoding="utf-8")
                self.assertEqual(said.stdout.splitlines(),
                                 [self.python, "-P", "-m", "jobos", "client", "run"])
        self.python = "/it's/python"
        with self.copy("/a=b"):
            self.assertEqual(autostart._Systemd("client").words()[0], "/usr/bin/env",
                             "the sign counts in the first word alone")

    def test_each_word_is_written_so_that_systemd_reads_it_back_unchanged(self):
        for word, written in (
                ("/opt/py-3.14/bin/python_3", "/opt/py-3.14/bin/python_3"),
                ("two words", '"two words"'),
                ("100%", "100%%"),
                ("a$b", "a$$b"),
                ('say "hi"', r'"say \"hi\""'),
                ("back\\slash", r'"back\\slash"'),
                ("it's", '"it\'s"'),
                ("semi;colon", '"semi;colon"'),
                ("", '""')):
            self.assertEqual(autostart._systemd_word(word), written, word)

    def test_a_login_without_a_user_manager_is_told_how_to_start_by_hand(self):
        for missing in ("the manager", "systemctl"):
            with self.subTest(missing), mock.patch.dict(os.environ, {"FAKE_NO_MANAGER": "1"}):
                if missing == "systemctl":
                    del os.environ["FAKE_NO_MANAGER"]
                    self.tools.discard("systemctl")
                with self.assertRaises(autostart.Unsupported) as refused:
                    autostart.on("server")
                self.assertIn("no systemd user manager", str(refused.exception))
                self.assertIn("jobos server run", str(refused.exception))
                self.assertFalse(self.unit(SERVER).exists(), "nothing is left half installed")
        code, out, err = self.run_command("client", "autostart", "on")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("jobos: "), err)
        self.assertIn("jobos client run", err)

    def test_what_systemctl_refuses_is_said_with_its_own_words(self):
        with mock.patch.dict(os.environ, {"FAKE_FAILS": "enable"}):
            with self.assertRaises(autostart.Failed) as failed:
                autostart.on("server")
            self.assertIn("`systemctl --user enable jobos-server.service` failed",
                          str(failed.exception))
            self.assertIn("Access denied", str(failed.exception))
            self.assertNotIn("noise", str(failed.exception))
            code, out, err = self.run_command("server", "autostart", "on")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("jobos: `systemctl --user enable"), err)
        self.assertEqual(len(err.strip().splitlines()), 1, err)

    def test_a_unit_that_cannot_be_stopped_is_not_removed(self):
        autostart.on("client")
        with mock.patch.dict(os.environ, {"FAKE_FAILS": "disable"}):
            with self.assertRaises(autostart.Failed) as failed:
                autostart.off("client")
        self.assertIn("`systemctl --user disable --now jobos-client.service` failed",
                      str(failed.exception))
        self.assertTrue(self.unit(CLIENT).exists())

    def test_a_server_started_by_hand_is_not_started_a_second_time_and_off_leaves_it(self):
        thread = self.server_runs()
        found = autostart.status("server")
        self.assertEqual((found["installed"], found["running"], found["how"]),
                         (False, True, "the systemd user unit jobos-server.service"))

        said = autostart.on("server")
        self.assertEqual(self.changes(), [RELOAD, systemctl("enable", SERVER)],
                         "enabled for the next login, and not started now")
        self.assertEqual(self.manager()["active"], [])
        self.assertIn("jobos-server.service is installed", said)
        self.assertIn("The server runs already, started by hand, and was left alone", said)
        self.assertIn("takes over at the next login", said)
        self.assertIn("run `jobos server autostart on` again", said)
        self.assertNotIn("was started now", said)
        self.assertIn("stops when you log out", said, "which is so of what the unit starts")
        found = autostart.status("server")
        self.assertEqual((found["installed"], found["running"], found["how"]),
                         (True, True, "the systemd user unit jobos-server.service"))

        # While it still runs, a second `on` finds nothing to do.
        before = self.changes()
        self.assertIn("already installed", autostart.on("server"))
        self.assertEqual(self.changes(), before)

        said = autostart.off("server")
        self.assertFalse(self.unit(SERVER).exists())
        self.assertIn("jobos-server.service is removed", said)
        self.assertIn("The server that runs now was started by hand and was left alone", said)
        self.assertIn("`jobos server stop` ends it", said)
        self.assertNotIn("is stopped", said)
        self.assertTrue(thread.is_alive())
        found = autostart.status("server")
        self.assertEqual((found["installed"], found["running"]), (False, True))

    def test_once_the_person_has_stopped_the_server_on_has_the_unit_start_it(self):
        self.server_runs()
        autostart.on("server")
        before = self.changes()
        self.assertIs(running.stop(paths.dirs()), True)
        self.assertIn("was started now", autostart.on("server"))
        self.assertEqual(self.changes()[len(before):], [systemctl("enable", SERVER),
                                                        systemctl("restart", SERVER)])
        self.assertEqual(self.manager()["active"], [SERVER])
        self.assertIn("What the entry had started is stopped", autostart.off("server"))
    def test_a_recorder_started_by_hand_is_not_started_a_second_time_and_off_leaves_it(self):
        self.recorder_runs()
        found = autostart.status("client")
        self.assertEqual((found["installed"], found["running"], found["how"]),
                         (False, True, "the systemd user unit jobos-client.service"))

        said = autostart.on("client")
        self.assertEqual(self.changes(), [RELOAD, systemctl("enable", CLIENT)])
        self.assertIn("The recorder runs already, started by hand, and was left alone", said)
        self.assertIn("takes over at the next login", said)
        self.assertIn("run `jobos client autostart on` again", said)
        found = autostart.status("client")
        self.assertEqual((found["installed"], found["running"]), (True, True))

        said = autostart.off("client")
        self.assertFalse(self.unit(CLIENT).exists())
        self.assertIn("The recorder that runs now was started by hand and was left alone", said)
        self.assertIn("`jobos client stop` ends it", said)
        found = autostart.status("client")
        self.assertEqual((found["installed"], found["running"]), (False, True))
    def test_a_recorder_that_the_unit_runs_is_not_taken_for_a_persons(self):
        """After a change of the unit's text the entry is installed anew while its own
        recorder runs. That recorder is the unit's, and is started again with the new text."""
        autostart.on("client")
        self.recorder_runs()
        self.unit(CLIENT).write_text("[Unit]\nDescription=an older text\n", encoding="utf-8")
        said = autostart.on("client")
        self.assertEqual(self.unit(CLIENT).read_text(encoding="utf-8"), UNIT.format(
            noun="recorder", more=NOT_AGAIN,
            command="/usr/bin/env /opt/py/bin/python3 -P -m jobos client run"))
        self.assertEqual(self.changes()[3:], [RELOAD, systemctl("enable", CLIENT),
                                              systemctl("restart", CLIENT)])
        self.assertIn("was started now", said)

    @unittest.skipIf(sys.platform == "win32", "Windows tells no start of a process")
    def test_the_recorder_is_known_by_its_process_as_the_stop_command_knows_it(self):
        ago = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 300))
        stopped = {"video": {"state": "stopped"}, "audio": {"state": "stopped"}}
        # A recorder that lives has not always written its status of late, on a full disk for
        # one, and one that was told to stop still delivers its last recordings. Either is
        # there for `jobos client stop` to end, and must not get a second recorder beside it.
        for said in ({"written_at": ago}, stopped):
            with self.subTest(said):
                self.recorder_runs(**said)
                self.assertTrue(autostart.status("client")["running"])
        self.recorder_runs(written_at=ago)
        autostart.on("client")
        self.assertEqual(self.changes(), [RELOAD, systemctl("enable", CLIENT)])

        # A status file outlives its recorder, and its number may be another program's by now.
        gone = subprocess.Popen([PYTHON, "-c", "pass"])
        gone.wait(30)
        for said in ({"started": "another moment"}, {"started": None}, {"pid": gone.pid}):
            with self.subTest(said):
                self.recorder_runs(**said)
                self.assertFalse(autostart.status("client")["running"])

    def test_where_no_start_of_a_process_is_told_the_status_has_to_be_new(self):
        """Windows does not tell when a process started. There a recorder runs for as long as
        its status is being written, and it has not said that it stopped."""
        ago = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 300))
        stopped = {"video": {"state": "stopped"}, "audio": {"state": "stopped"}}
        with mock.patch.object(autostart, "_starts_are_told", lambda: False):
            self.recorder_runs(started=None)
            self.assertTrue(autostart.status("client")["running"])
            for said in ({"written_at": ago}, stopped):
                with self.subTest(said):
                    self.recorder_runs(started=None, **said)
                    self.assertFalse(autostart.status("client")["running"])
    def test_a_unit_that_was_disabled_by_hand_is_not_installed_and_on_enables_it(self):
        autostart.on("client")
        self.tool("systemctl", "--user", "disable", "--now", CLIENT)
        self.assertFalse(autostart.status("client")["installed"])
        before = self.changes()
        autostart.on("client")
        self.assertEqual(self.changes()[len(before):], [systemctl("enable", CLIENT),
                                                        systemctl("restart", CLIENT)],
                         "the unit's text is as it should be, so nothing is written or reloaded")

    def installing(self, start, active, changed):
        """The calls that change something while the server's unit is installed anew: with
        or without a start, for a unit that runs or does not, whose file is as it should be
        or holds another text."""
        way = autostart._Systemd("server")
        way.install(start=False, active=False)
        if changed:
            way.path.write_text("[Unit]\nDescription=an older text\n", encoding="utf-8")
        before = self.changes()
        way.install(start=start, active=active)
        return self.changes()[len(before):]

    def test_a_unit_that_does_not_run_is_enabled_and_then_restarted(self):
        """A unit that is stopped, one that failed, and one that systemd waits to start
        again after a failure. A restart sets back the count of restarts by which the wait
        of the server's unit grows. A start keeps that count, and so does enabling the
        unit with `--now`, which starts it."""
        self.assertEqual(self.installing(start=True, active=False, changed=False),
                         [systemctl("enable", SERVER), systemctl("restart", SERVER)])
        self.assertEqual(self.installing(start=True, active=False, changed=True),
                         [RELOAD, systemctl("enable", SERVER), systemctl("restart", SERVER)])

    def test_a_unit_that_runs_and_whose_file_is_the_same_is_enabled_and_left_alone(self):
        self.assertEqual(self.installing(start=True, active=True, changed=False),
                         [systemctl("enable", SERVER)])

    def test_a_unit_that_runs_and_whose_file_changed_is_restarted_with_the_new_file(self):
        self.assertEqual(self.installing(start=True, active=True, changed=True),
                         [RELOAD, systemctl("enable", SERVER), systemctl("restart", SERVER)])

    def test_without_a_start_a_unit_is_enabled_and_nothing_more(self):
        for active in (False, True):
            with self.subTest(active=active):
                self.assertEqual(self.installing(start=False, active=active, changed=False),
                                 [systemctl("enable", SERVER)])
                self.assertEqual(self.installing(start=False, active=active, changed=True),
                                 [RELOAD, systemctl("enable", SERVER)])

    def test_on_restarts_a_server_whose_unit_is_installed_and_does_not_run(self):
        """So for a server that failed and that systemd waits to start again: of such a
        unit `systemctl is-active` says no, as the stand-in does of one that was stopped."""
        autostart.on("server")
        self.tool("systemctl", "--user", "stop", SERVER)
        before = self.changes()
        said = autostart.on("server")
        self.assertEqual(self.changes()[len(before):],
                         [systemctl("enable", SERVER), systemctl("restart", SERVER)])
        self.assertEqual(self.manager()["active"], [SERVER])
        self.assertIn("The server was started now.", said)

    def test_on_never_enables_a_unit_with_a_start_in_the_same_call(self):
        """Not the first time, not for a unit that does not run, and not for one whose
        file changed."""
        for role in autostart.ROLES:
            way = autostart._Systemd(role)
            autostart.on(role)
            self.tool("systemctl", "--user", "stop", way.unit)
            autostart.on(role)
            way.path.write_text("[Unit]\nDescription=an older text\n", encoding="utf-8")
            autostart.on(role)
        asked = [call for call in self.manager()["calls"] if "enable" in call]
        self.assertEqual(len(asked), 6)
        self.assertEqual([call for call in asked if "--now" in call], [])

    def test_status_says_whether_the_entry_is_there_and_whether_the_role_runs(self):
        found = autostart.status("server")
        self.assertEqual((found["installed"], found["running"], found["how"]),
                         (False, False, "the systemd user unit jobos-server.service"))
        self.assertIn("Nothing starts the server when you log in", found["detail"])
        self.assertIn("jobos-server.service is not installed", found["detail"])
        self.assertIn("`jobos server autostart on`", found["detail"])
        self.assertIn("The server does not run now.", found["detail"])
        self.assertEqual(self.changes(), [], "asking changes nothing")

        autostart.on("server")
        before = self.changes()
        self.server_runs()
        found = autostart.status("server")
        self.assertEqual((found["installed"], found["running"]), (True, True))
        self.assertIn("The server starts when you log in", found["detail"])
        self.assertIn("jobos-server.service is installed", found["detail"])
        self.assertIn("The server runs now.", found["detail"])
        code, out, err = self.run_command("server", "autostart", "status")
        self.assertEqual((code, out, err), (0, found["detail"] + "\n", ""))
        self.assertEqual(self.changes(), before)

    def test_a_role_that_does_not_run_is_started_by_its_entry_where_it_has_one(self):
        """`jobos server run` beside an entry would fill the terminal, and the server would end with
        its window. The two commands of the recorder are those that its status names."""
        for role in ("server", "client"):
            self.assertStartedByItsEntry(role)
        self.assertEqual((describe.BY_HAND, describe.AT_LOGIN),
                         ("jobos client run", "jobos client autostart on"))
        autostart.on("server")
        self.tools.clear()
        self.assertEqual(autostart.start_with("server"), "jobos server run", "nobody can be asked")

    def test_status_says_so_when_it_cannot_tell_whether_the_role_runs(self):
        with mock.patch.object(autostart, "runs", side_effect=PermissionError("not yours")):
            found = autostart.status("client")
        self.assertIsNone(found["running"])
        self.assertIn("Whether the recorder runs now cannot be told", found["detail"])

    def test_the_command_takes_on_off_and_status_and_nothing_else(self):
        err = io.StringIO()
        with contextlib.redirect_stderr(err), self.assertRaises(SystemExit) as stop:
            cli.main(["server", "autostart", "sideways"])
        self.assertEqual(stop.exception.code, 2)
        code, out, err = self.run_command("client", "autostart", "on")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("jobos-client.service is installed", out)
        code, out, err = self.run_command("client", "autostart", "off")
        self.assertEqual((code, err), (0, ""))
        self.assertIn("jobos-client.service is removed", out)


AGENT = "tech.jobos"


class Launchd(Fixture):
    """macOS: a launchd agent."""

    SYSTEM = "darwin"
    TOOLS = ("launchctl",)

    def setUp(self):
        super().setUp()
        # The program of the helper application, where the recorder's settings say it is.
        self.app = self.tmp / "Apps" / "JobOS.app" / "Contents" / "MacOS" / "JobOS"
        self.app.parent.mkdir(parents=True)
        self.app.write_text("a stand-in for the program", encoding="utf-8")
        files.write_json(paths.prepare(paths.dirs()).config / "recorder.json",
                         {"app": str(self.app)})
        # The two directories in which it is looked for otherwise.
        self.own = self.home / "Applications" / "JobOS.app" / "Contents" / "MacOS" / "JobOS"
        for patch in (mock.patch.object(autostart, "POLL_SECONDS", 0.01),
                      mock.patch.object(macos, "app_dirs", lambda: (
                          self.home / "Applications", self.tmp / "Applications"))):
            patch.start()
            self.addCleanup(patch.stop)

    def plist(self, label):
        return self.home / "Library" / "LaunchAgents" / f"{label}.plist"

    def bootstrap(self, label):
        return ["launchctl", "bootstrap", "gui/4242", str(self.plist(label))]

    def bootout(self, label):
        return ["launchctl", "bootout", f"gui/4242/{label}"]

    def test_on_writes_the_agent_and_has_launchd_load_it(self):
        said = autostart.on("server")
        log = str(paths.dirs().state / "server.log")
        self.assertEqual(plistlib.loads(self.plist(f"{AGENT}.server").read_bytes()), {
            "Label": f"{AGENT}.server",
            "ProgramArguments": ["/opt/py/bin/python3", "-P", "-m", "jobos", "server", "run"],
            "RunAtLoad": True,
            "KeepAlive": {"SuccessfulExit": False},
            "ExitTimeOut": 60,
            "StandardOutPath": log,
            "StandardErrorPath": log,
            "EnvironmentVariables": {"PATH": f"{self.bin}:/usr/bin:/bin:/usr/sbin:/sbin"},
        })
        self.assertEqual(self.changes(), [self.bootstrap(f"{AGENT}.server")])
        self.assertEqual(self.manager()["loaded"], [f"{AGENT}.server"])
        self.assertEqual(said.splitlines(), [
            f"The launchd agent {AGENT}.server is installed: the server starts when you log in.",
            "The server was started now.",
            "macOS can show a notice now that \"python3\" can run in the background: that is "
            "JobOS's server."],
            "the server records nothing, so macOS asks nothing")

    def test_only_the_notice_of_macos_that_does_not_name_jobos_is_explained(self):
        """That of the recorder names the application JobOS. Without the setup, which hears of it as
        well (`asks`), a server that runs already gets its entry all the same."""
        notice = "macOS can show a notice now"
        self.assertNotIn(notice, autostart.on("client"))
        self.server_runs()
        self.assertIn(notice, autostart.on("server", asks=True))
        self.assertNotIn(notice, autostart.on("server"), "nothing was installed this time")
        with mock.patch.object(autostart._Launchd, "current", lambda way: False), \
                mock.patch.object(autostart, "_switched_off", lambda way: "it is switched off."):
            self.assertNotIn(notice, autostart.on("server"))

    def test_the_directory_of_the_log_is_there_before_launchd_needs_it(self):
        with self.copy(self.tmp / "a new copy"):
            autostart.on("server")
            self.assertTrue(paths.dirs().state.is_dir())

    @unittest.skipUnless(os.name == "posix", "mode bits are a POSIX matter")
    def test_the_log_is_closed_to_the_other_accounts(self):
        """launchd makes one that everybody can read where there is none, and an earlier JobOS has
        left such a one. What a link leads to is the person's."""
        state, theirs = paths.dirs().state, self.tmp / "theirs"
        for path in (state / "client.log", theirs):
            path.write_text("what it said\n", encoding="utf-8")
            path.chmod(0o644)
        for role in ("server", "client"):
            autostart.on(role)
        (state / "icon.log").symlink_to(theirs)
        autostart._way("icon").install(start=False, active=False)
        self.assertEqual([(stat.S_IMODE(path.stat().st_mode), path.read_text(encoding="utf-8"))
                          for path in (state / "server.log", state / "client.log", theirs)],
                         [(0o600, ""), (0o600, "what it said\n"), (0o644, "what it said\n")])

    def test_without_ffmpeg_the_path_is_the_systems_own(self):
        """An ffmpeg that the settings name by its path is not looked for in a directory."""
        elsewhere = self.ffmpeg().rename(self.tmp / "ffmpeg.exe")
        files.write_json(paths.dirs().config / "server.json", {"ffmpeg": str(elsewhere)})
        autostart.on("server")
        agent = plistlib.loads(self.plist(f"{AGENT}.server").read_bytes())
        self.assertEqual(agent["EnvironmentVariables"], {"PATH": "/usr/bin:/bin:/usr/sbin:/sbin"})

    def test_the_recorder_is_started_through_the_helper_application(self):
        said = autostart.on("client")
        agent = plistlib.loads(self.plist(f"{AGENT}.client").read_bytes())
        self.assertEqual(agent["ProgramArguments"], [
            str(self.app), "run", "/opt/py/bin/python3", "-P", "-m", "jobos", "client", "run"])
        self.assertEqual(agent["StandardErrorPath"], str(paths.dirs().state / "client.log"))
        # What the person will be asked, and about which program.
        self.assertIn("about that application, not about the terminal", said)
        self.assertIn("`jobos client allow` has macOS ask them: for the microphone (choose "
                      "Allow)", said)
        self.assertIn("for the screen (choose Open System Settings", said)
        self.assertIn("once more when the first recording starts", said)

    def test_what_records_and_the_icon_have_the_turns_of_an_application(self):
        """Without a type launchd holds a program back, and beside others that take every processor
        a recorder that is held back records nothing."""
        for role, wanted in (("client", "Interactive"), ("icon", "Interactive"), ("server", None)):
            with self.subTest(role):
                agent = plistlib.loads(autostart._Launchd(role).definition())
                self.assertEqual(agent.get("ProcessType"), wanted)

    def test_without_a_setting_the_recorder_is_started_through_the_application_that_is_found(
            self):
        (paths.dirs().config / "recorder.json").unlink()
        self.own.parent.mkdir(parents=True)
        self.own.write_text("a stand-in for the program", encoding="utf-8")
        autostart.on("client")
        agent = plistlib.loads(self.plist(f"{AGENT}.client").read_bytes())
        self.assertEqual(agent["ProgramArguments"][:2], [str(self.own), "run"])

    def test_without_the_helper_application_no_agent_is_installed_for_the_recorder(self):
        self.app.unlink()
        with self.assertRaises(autostart.Unsupported) as refused:
            autostart.on("client")
        self.assertIn(f"The helper application is not at {self.own}. ", str(refused.exception))
        self.assertIn(" Build it with `jobos client helper build`, then run `jobos client "
                      "autostart on` again. ", str(refused.exception))
        self.assertIn("jobos client run", str(refused.exception))
        self.assertFalse(self.plist(f"{AGENT}.client").exists())
        self.assertEqual(self.changes(), [])
        self.assertIn("is installed", autostart.on("server"), "the server needs no helper")

    def test_on_a_second_time_changes_nothing_and_says_that_the_entry_is_there(self):
        autostart.on("client")
        self.recorder_runs()
        os.utime(self.plist(f"{AGENT}.client"), (1, 1))
        before = self.changes()
        said = autostart.on("client")
        self.assertEqual(self.changes(), before)
        self.assertEqual(self.plist(f"{AGENT}.client").stat().st_mtime, 1)
        self.assertIn(f"{AGENT}.client is already installed", said)

    def test_off_has_launchd_end_the_agent_and_removes_it(self):
        autostart.on("server")
        self.server_runs()          # stands for the server that the agent runs
        said = autostart.off("server")
        self.assertEqual(self.changes()[1:], [self.bootout(f"{AGENT}.server")])
        self.assertEqual(self.manager()["loaded"], [])
        self.assertFalse(self.plist(f"{AGENT}.server").exists())
        self.assertIn(f"{AGENT}.server is removed", said)
        self.assertIn("What the entry had started is stopped", said)
        self.assertNotIn("by hand", said)

    def test_off_with_nothing_installed_says_so_and_is_no_failure(self):
        self.tools.clear()
        code, out, err = self.run_command("client", "autostart", "off")
        self.assertEqual((code, err), (0, ""))
        self.assertIn(f"{AGENT}.client is not installed", out)
        self.assertIsNone(self.manager())

    def test_off_waits_for_an_agent_whose_program_is_still_closing_its_files(self):
        autostart.on("client")
        with mock.patch.dict(os.environ, {"FAKE_BOOTOUT": "slow"}):
            autostart.off("client")
        found = self.manager()
        self.assertEqual((found["loaded"], found["leaving"]), ([], []))
        asked = ["launchctl", "print", f"gui/4242/{AGENT}.client"]
        self.assertEqual(found["calls"][-2:], [asked, asked],
                         "it asked again until the agent was gone")
        self.assertFalse(self.plist(f"{AGENT}.client").exists())

    def test_an_agent_that_launchd_does_not_end_is_not_removed(self):
        autostart.on("server")
        asked = time.monotonic()
        with mock.patch.dict(os.environ, {"FAKE_FAILS": "bootout"}):
            with self.assertRaises(autostart.Failed) as failed:
                autostart.off("server")
        self.assertLess(time.monotonic() - asked, 30, "a refusal is not waited out")
        self.assertIn(f"`launchctl bootout gui/4242/{AGENT}.server` failed", str(failed.exception))
        self.assertIn("Input/output error", str(failed.exception))
        self.assertTrue(self.plist(f"{AGENT}.server").exists())


    def test_a_second_copy_has_an_agent_of_its_own_that_passes_its_home_on(self):
        first, second = self.tmp / "first copy", self.tmp / "second"
        labels = {}
        for home in (first, second):
            digest = hashlib.sha256(str(home).encode("utf-8")).hexdigest()[:8]
            labels[home] = f"{AGENT}.server.{digest}"
            with self.copy(home):
                autostart.on("server")
        autostart.on("server")
        agent = plistlib.loads(self.plist(labels[first]).read_bytes())
        self.assertEqual(agent["Label"], labels[first])
        self.assertEqual(agent["ProgramArguments"], [
            "/opt/py/bin/python3", "-P", "-m", "jobos", "--home", str(first), "server", "run"])
        self.assertEqual(agent["StandardOutPath"], str(first / "state" / "server.log"))
        self.assertEqual(sorted(self.manager()["loaded"]),
                         sorted([f"{AGENT}.server", *labels.values()]))

        with self.copy(second):
            autostart.off("server")
        autostart.off("server")
        self.assertEqual(self.manager()["loaded"], [labels[first]])
        self.assertEqual([path.name for path in self.plist("x").parent.iterdir()],
                         [f"{labels[first]}.plist"])
        with self.copy(first):
            self.assertEqual(autostart.status("server")["how"],
                             f"the launchd agent {labels[first]}")

    def test_what_launchctl_refuses_is_said_with_its_own_words(self):
        with mock.patch.dict(os.environ, {"FAKE_FAILS": "bootstrap"}):
            with self.assertRaises(autostart.Failed) as failed:
                autostart.on("server")
            self.assertIn("`launchctl bootstrap gui/4242 ", str(failed.exception))
            self.assertIn("Bootstrap failed: 5: Input/output error", str(failed.exception))
            code, out, err = self.run_command("server", "autostart", "on")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("jobos: `launchctl bootstrap"), err)

    def test_without_launchctl_the_person_is_told_how_to_start_by_hand(self):
        self.tools.clear()
        with self.assertRaises(autostart.Unsupported) as refused:
            autostart.on("server")
        self.assertIn("launchctl", str(refused.exception))
        self.assertIn("jobos server run", str(refused.exception))
        self.assertFalse(self.plist(f"{AGENT}.server").exists())

    def test_a_server_started_by_hand_is_not_started_a_second_time_and_off_leaves_it(self):
        thread = self.server_runs()
        found = autostart.status("server")
        self.assertEqual((found["installed"], found["running"], found["how"]),
                         (False, True, f"the launchd agent {AGENT}.server"))

        said = autostart.on("server")
        self.assertTrue(self.plist(f"{AGENT}.server").exists(), "launchd loads it at the login")
        self.assertEqual(self.changes(), [], "loading it now would start a second server")
        self.assertIn(f"{AGENT}.server is installed", said)
        self.assertIn("The server runs already, started by hand, and was left alone", said)
        self.assertIn("takes over at the next login", said)
        self.assertIn("run `jobos server autostart on` again", said)
        found = autostart.status("server")
        self.assertEqual((found["installed"], found["running"]), (True, True))

        self.assertIn("already installed", autostart.on("server"))
        self.assertEqual(self.changes(), [])

        said = autostart.off("server")
        self.assertFalse(self.plist(f"{AGENT}.server").exists())
        self.assertEqual(self.manager()["loaded"], [])
        self.assertIn(f"{AGENT}.server is removed", said)
        self.assertIn("The server that runs now was started by hand and was left alone", said)
        self.assertIn("`jobos server stop` ends it", said)
        self.assertTrue(thread.is_alive())
        found = autostart.status("server")
        self.assertEqual((found["installed"], found["running"]), (False, True))

    def test_once_the_person_has_stopped_the_server_on_has_launchd_start_it(self):
        self.server_runs()
        autostart.on("server")
        self.assertIs(running.stop(paths.dirs()), True)
        self.assertIn("was started now", autostart.on("server"))
        self.assertEqual(self.changes(), [self.bootstrap(f"{AGENT}.server")])

    def test_a_recorder_started_by_hand_is_not_started_a_second_time_and_off_leaves_it(self):
        self.recorder_runs()
        self.assertEqual(autostart.status("client")["running"], True)
        said = autostart.on("client")
        self.assertTrue(self.plist(f"{AGENT}.client").exists())
        self.assertEqual((self.changes(), self.manager()["loaded"]), ([], []))
        self.assertIn("The recorder runs already, started by hand, and was left alone", said)
        self.assertIn("macOS asks", said, "the agent will run it at the next login")
        found = autostart.status("client")
        self.assertEqual((found["installed"], found["running"], found["how"]),
                         (True, True, f"the launchd agent {AGENT}.client"))

        said = autostart.off("client")
        self.assertFalse(self.plist(f"{AGENT}.client").exists())
        self.assertIn("The recorder that runs now was started by hand and was left alone", said)
        found = autostart.status("client")
        self.assertEqual((found["installed"], found["running"]), (False, True))
    def test_an_agent_whose_file_changed_is_loaded_anew(self):
        """launchd reads an agent's file when it loads the agent, and not again. So the
        recorder that the agent runs is ended and started with the new file."""
        autostart.on("client")
        self.recorder_runs()
        self.plist(f"{AGENT}.client").write_bytes(plistlib.dumps({"Label": f"{AGENT}.client"}))
        said = autostart.on("client")
        self.assertEqual(self.changes()[1:], [self.bootout(f"{AGENT}.client"),
                                              self.bootstrap(f"{AGENT}.client")])
        self.assertEqual(plistlib.loads(self.plist(f"{AGENT}.client").read_bytes())[
            "ProgramArguments"][1:], ["run", "/opt/py/bin/python3", "-P", "-m", "jobos", "client",
                                      "run"])
        self.assertIn("was started now", said)

    def test_an_agent_whose_program_has_ended_is_started_again(self):
        """After `jobos server stop` the agent is still loaded, and launchd does not start a
        program again that ended well. `on` starts it by loading the agent anew."""
        autostart.on("server")
        self.assertIn("was started now", autostart.on("server"))
        self.assertEqual(self.changes()[1:], [self.bootout(f"{AGENT}.server"),
                                              self.bootstrap(f"{AGENT}.server")])

    def test_a_role_that_does_not_run_is_started_by_its_entry_where_it_has_one(self):
        self.assertStartedByItsEntry("server")

    def test_status_says_whether_the_agent_is_there_and_whether_the_role_runs(self):
        found = autostart.status("client")
        self.assertEqual((found["installed"], found["running"], found["how"]),
                         (False, False, f"the launchd agent {AGENT}.client"))
        autostart.on("client")
        self.recorder_runs()
        found = autostart.status("client")
        self.assertEqual((found["installed"], found["running"]), (True, True))
        self.assertIn(f"{AGENT}.client is installed", found["detail"])


class Registry:
    """A stand-in for the `winreg` module: the values under one account's keys. A value that is
    no text is kept with its type, as a pair of the two."""

    HKEY_CURRENT_USER, HKEY_LOCAL_MACHINE = "HKEY_CURRENT_USER", "HKEY_LOCAL_MACHINE"
    KEY_READ, KEY_SET_VALUE = 0x20019, 0x0002
    REG_NONE, REG_SZ, REG_BINARY, REG_DWORD = 0, 1, 3, 4

    def __init__(self):
        self.keys = {}
        self.changes = []
        self.refuses = False

    def missing(self):
        return FileNotFoundError(2, "The system cannot find the file specified")

    @contextlib.contextmanager
    def OpenKey(self, root, path, reserved=0, access=KEY_READ):
        if self.refuses:
            raise PermissionError(13, "Access is denied")
        if root != self.HKEY_CURRENT_USER or path not in self.keys:
            raise self.missing()
        yield path, access

    @contextlib.contextmanager
    def CreateKey(self, root, path):
        if self.refuses:
            raise PermissionError(13, "Access is denied")
        self.keys.setdefault(path, {})
        yield path, self.KEY_SET_VALUE

    def QueryValueEx(self, key, name):
        if key[1] != self.KEY_READ:
            raise PermissionError(13, "Access is denied")
        if name not in self.keys[key[0]]:
            raise self.missing()
        value = self.keys[key[0]][name]
        return value if isinstance(value, tuple) else (value, self.REG_SZ)

    def SetValueEx(self, key, name, reserved, kind, value):
        if key[1] != self.KEY_SET_VALUE or kind != self.REG_SZ:
            raise PermissionError(13, "Access is denied")
        self.keys[key[0]][name] = value
        self.changes.append(("set", name))

    def DeleteValue(self, key, name):
        if key[1] != self.KEY_SET_VALUE:
            raise PermissionError(13, "Access is denied")
        if name not in self.keys[key[0]]:
            raise self.missing()
        del self.keys[key[0]][name]
        self.changes.append(("delete", name))

    def DeleteKey(self, root, path):
        with self.OpenKey(root, path):
            del self.keys[path]


RUN = r"Software\Microsoft\Windows\CurrentVersion\Run"
START_DETACHED = autostart._detached


class RunKey(Fixture):
    """Windows: a value of the account's `Run` key."""

    SYSTEM = "win32"
    TOOLS = ()

    def setUp(self):
        super().setUp()
        self.registry = Registry()
        # Beside the running Python, in a directory whose name has a blank as on Windows.
        scripts = self.tmp / "Program Files" / "Python"
        scripts.mkdir(parents=True)
        for name in ("python.exe", "pythonw.exe"):
            (scripts / name).write_text("a stand-in for the program", encoding="utf-8")
        self.python = str(scripts / "python.exe")
        self.pythonw = str(scripts / "pythonw.exe")
        self.started = []
        for patch in (mock.patch.object(autostart, "_winreg", lambda: self.registry),
                      mock.patch.object(autostart, "_detached", self.started.append),
                      mock.patch.object(autostart, "POLL_SECONDS", 0.01)):
            patch.start()
            self.addCleanup(patch.stop)

    def value(self, name):
        return self.registry.keys.get(RUN, {}).get(name)

    def test_on_writes_the_value_and_starts_the_role(self):
        said = autostart.on("server")
        self.assertEqual(self.registry.keys, {
            RUN: {"JobOS server": f'"{self.pythonw}" -P -m jobos server run'}})
        self.assertEqual(self.started, [[self.pythonw, "-P", "-m", "jobos", "server", "run"]])
        self.assertIn('The value "JobOS server" of the registry key HKCU\\' + RUN
                      + " is installed", said)
        self.assertIn("the server starts when you log in", said)
        self.assertIn("was started now", said)
        self.assertEqual(said.splitlines()[-1], "It runs without a window, and writes what it "
                         f"would print to {paths.dirs().state / 'server.log'}.")

    def test_the_setup_says_where_the_output_goes_as_well(self):
        self.assertEqual(autostart.on("server", asks=True), autostart.on("server"))

    def test_the_recorders_value_runs_the_recorder(self):
        autostart.on("client")
        self.assertEqual(self.value("JobOS client"), f'"{self.pythonw}" -P -m jobos client run')
        self.assertEqual(self.started, [[self.pythonw, "-P", "-m", "jobos", "client", "run"]])

    def test_the_command_line_is_written_as_windows_takes_it_apart(self):
        for words, line in (
                (["C:\\Python\\pythonw.exe", "-m", "jobos", "server", "run"],
                 "C:\\Python\\pythonw.exe -m jobos server run"),
                (["C:\\Program Files\\Python 3\\pythonw.exe", "-m", "jobos", "--home",
                  "D:\\a second copy\\", "client", "run"],
                 '"C:\\Program Files\\Python 3\\pythonw.exe" -m jobos --home '
                 '"D:\\a second copy\\\\" client run'),
                (["100%", 'the "new" one', ""], '100% "the \\"new\\" one" ""')):
            self.assertEqual(autostart._windows_line(words), line)

    def test_the_role_is_started_apart_from_the_terminal_and_without_its_streams(self):
        """A program that Windows starts at login has no streams, and writes to its log
        instead. One that `on` starts is to behave the same."""
        words = [self.pythonw, "-m", "jobos", "server", "run"]
        with mock.patch.object(subprocess, "Popen") as popen:
            START_DETACHED(words)
        popen.assert_called_once()
        (started,), options = popen.call_args
        self.assertEqual(started, words)
        # DETACHED_PROCESS and CREATE_NEW_PROCESS_GROUP.
        self.assertEqual(options.pop("creationflags"), 0x00000008 | 0x00000200)
        self.assertEqual(options, {"close_fds": True, "cwd": str(self.home)})
        with mock.patch.object(subprocess, "Popen", side_effect=FileNotFoundError(2, "gone")):
            with self.assertRaises(autostart.Failed) as failed:
                START_DETACHED(words)
        self.assertIn(self.pythonw, str(failed.exception))

    def test_without_pythonw_nothing_is_installed(self):
        os.unlink(self.pythonw)
        with self.assertRaises(autostart.Unsupported) as refused:
            autostart.on("server")
        self.assertIn("pythonw.exe", str(refused.exception))
        self.assertIn("jobos server run", str(refused.exception))
        self.assertEqual((self.registry.keys, self.started), ({}, []))

    def test_on_a_second_time_changes_nothing_and_says_that_the_entry_is_there(self):
        autostart.on("client")
        self.recorder_runs()
        said = autostart.on("client")
        self.assertEqual(self.registry.changes, [("set", "JobOS client")])
        self.assertEqual(len(self.started), 1)
        self.assertIn('"JobOS client"', said)
        self.assertIn("is already installed", said)

    def test_a_server_started_by_hand_is_not_started_a_second_time_and_off_leaves_it(self):
        thread = self.server_runs()
        found = autostart.status("server")
        self.assertEqual((found["installed"], found["running"], found["how"]), (
            False, True, 'the value "JobOS server" of the registry key HKCU\\' + RUN))

        said = autostart.on("server")
        self.assertEqual(self.value("JobOS server"), f'"{self.pythonw}" -P -m jobos server run')
        self.assertEqual(self.started, [], "the value is there for the next login, no more")
        self.assertIn("The server runs already, started by hand, and was left alone", said)
        self.assertIn("takes over at the next login", said)
        self.assertIn("run `jobos server autostart on` again", said)
        # That server runs in the terminal it was started in, and prints there.
        self.assertNotIn("without a window", said)
        self.assertNotIn("server.log", said)
        self.assertEqual(len(said.splitlines()), 2, said)
        found = autostart.status("server")
        self.assertEqual((found["installed"], found["running"]), (True, True))

        self.assertIn("already installed", autostart.on("server"))
        self.assertEqual((self.registry.changes, self.started), ([("set", "JobOS server")], []))

        said = autostart.off("server")
        self.assertEqual(self.registry.keys, {RUN: {}})
        self.assertIn('"JobOS server"', said)
        self.assertIn("is removed", said)
        self.assertIn("The server that runs now was started by hand and was left alone", said)
        self.assertIn("`jobos server stop` ends it", said)
        self.assertTrue(thread.is_alive(), "a server that a person started was ended")
        found = autostart.status("server")
        self.assertEqual((found["installed"], found["running"]), (False, True))

    def test_once_the_person_has_stopped_the_server_on_starts_it(self):
        self.server_runs()
        autostart.on("server")
        self.assertIs(running.stop(paths.dirs()), True)
        self.assertIn("was started now", autostart.on("server"))
        self.assertEqual(self.started, [[self.pythonw, "-P", "-m", "jobos", "server", "run"]])

    def test_a_recorder_started_by_hand_is_not_started_a_second_time_and_off_leaves_it(self):
        self.recorder_runs()
        self.assertTrue(autostart.status("client")["running"])
        said = autostart.on("client")
        self.assertEqual(self.value("JobOS client"), f'"{self.pythonw}" -P -m jobos client run')
        self.assertEqual(self.started, [])
        self.assertIn("The recorder runs already, started by hand, and was left alone", said)
        self.assertIn("takes over at the next login", said)
        self.assertNotIn("without a window", said)
        self.assertNotIn("client.log", said)
        found = autostart.status("client")
        self.assertEqual((found["installed"], found["running"], found["how"]), (
            True, True, 'the value "JobOS client" of the registry key HKCU\\' + RUN))

        with mock.patch.object(windows, "request_stop") as asked:
            said = autostart.off("client")
        asked.assert_not_called()
        self.assertEqual(self.registry.keys, {RUN: {}})
        self.assertIn("The recorder that runs now was started by hand and was left alone", said)
        self.assertIn("`jobos client stop` ends it", said)
        found = autostart.status("client")
        self.assertEqual((found["installed"], found["running"]), (False, True))
    def test_a_value_that_names_another_python_is_written_anew(self):
        """After JobOS was installed anew elsewhere, the value still names the old place."""
        self.registry.keys[RUN] = {"JobOS client": "C:\\old\\pythonw.exe -m jobos client run"}
        self.recorder_runs()
        said = autostart.on("client")
        self.assertEqual(self.value("JobOS client"), f'"{self.pythonw}" -P -m jobos client run')
        self.assertIn("is installed", said)
        self.assertNotIn("already installed", said)
        self.assertEqual(self.started, [], "the recorder a person started is left alone")
        self.assertNotIn("without a window", said, "and it runs in that person's terminal")

    def test_a_role_that_the_old_value_started_is_ended_and_started_with_the_new_one(self):
        self.registry.keys[RUN] = {"JobOS client": "C:\\old\\pythonw.exe -m jobos client run"}
        self.recorder_runs()
        self.without_a_terminal("client")
        asked = mock.create_autospec(windows.request_stop, side_effect=[True, False, False])
        with mock.patch.object(windows, "request_stop", asked):
            said = autostart.on("client")
        self.assertEqual(asked.call_count, 2, "the old recorder was asked to end, and had")
        asked.assert_called_with(pairing.ring_dir(paths.dirs()))
        self.assertEqual(self.value("JobOS client"), f'"{self.pythonw}" -P -m jobos client run')
        self.assertEqual(self.started, [[self.pythonw, "-P", "-m", "jobos", "client", "run"]])
        self.assertIn("was started now", said)
        self.assertEqual(said.splitlines()[-1], "It runs without a window, and writes what it "
                         f"would print to {paths.dirs().state / 'client.log'}.")

    def test_off_removes_the_value_and_asks_the_recorder_to_end_until_it_has(self):
        autostart.on("client")
        self.recorder_runs()
        self.without_a_terminal("client")
        asked = mock.create_autospec(windows.request_stop,
                                     side_effect=[True, True, True, False, False])
        with mock.patch.object(windows, "request_stop", asked):
            said = autostart.off("client")
        self.assertEqual(self.registry.keys, {RUN: {}})
        self.assertEqual(asked.call_count, 4, "it asked until there was no recorder to ask")
        self.assertEqual({call.args for call in asked.call_args_list},
                         {(pairing.ring_dir(paths.dirs()),)},
                         "the recorder of this copy's ring is the one that is asked")
        self.assertIn('The value "JobOS client"', said)
        self.assertIn("is removed", said)
    def test_off_says_so_when_the_recorder_does_not_end(self):
        autostart.on("client")
        self.recorder_runs()
        self.without_a_terminal("client")
        with mock.patch.object(windows, "request_stop", autospec=True, return_value=True), \
                mock.patch.object(client_cli, "STOP_SECONDS", 0.05):
            with self.assertRaises(autostart.Failed) as failed:
                autostart.off("client")
        self.assertIn("the recorder did not end within 0.05 seconds", str(failed.exception))
        self.assertIsNone(self.value("JobOS client"), "it no longer starts at login, though")
    def test_off_ends_the_server_that_the_entry_started_as_the_stop_command_does(self):
        thread = self.server_runs()
        self.without_a_terminal("server")
        autostart.on("server")
        self.assertEqual(self.started, [], "the server ran already")
        said = autostart.off("server")
        self.assertEqual(self.registry.keys, {RUN: {}})
        thread.join(10)
        self.assertFalse(thread.is_alive())
        self.assertIsNone(running.find(paths.dirs()))
        self.assertIn("What the entry had started is stopped", said)
        self.assertNotIn("by hand", said)
    def test_off_says_what_keeps_the_server_from_ending(self):
        self.server_runs()
        self.without_a_terminal("server")
        for answer, said in (
                ({"side_effect": running.Refused("the server at 127.0.0.1:8760 stays")},
                 "the server at 127.0.0.1:8760 stays"),
                ({"return_value": False}, "the server did not end within 15 seconds")):
            autostart.on("server")
            with mock.patch.object(running, "stop", **answer):
                with self.assertRaises(autostart.Failed) as failed:
                    autostart.off("server")
            self.assertIn(said, str(failed.exception))
    def test_off_ends_no_other_copys_recorder_for_one_of_its_own_that_has_ended(self):
        """A recorder is asked to end only while this copy's own notes say that it runs.
        What a recorder left behind when it ended must not have anything asked."""
        autostart.on("client")
        self.recorder_runs(started="another moment", video={"state": "stopped"},
                           audio={"state": "stopped"})
        self.without_a_terminal("client")
        with mock.patch.object(windows, "request_stop", return_value=False) as asked:
            self.assertIn("is removed", autostart.off("client"))
        asked.assert_not_called()
        self.assertEqual(self.registry.keys, {RUN: {}})

    def test_off_with_nothing_installed_says_so_and_ends_nothing(self):
        self.recorder_runs()
        with mock.patch.object(windows, "request_stop") as asked:
            code, out, err = self.run_command("client", "autostart", "off")
        self.assertEqual((code, err), (0, ""))
        self.assertIn('"JobOS client"', out)
        self.assertIn("is not installed", out)
        self.assertEqual(self.registry.keys, {})
        asked.assert_not_called()

    def test_a_second_copy_has_a_value_of_its_own_that_passes_its_home_on(self):
        first = self.tmp / "first copy"
        digest = hashlib.sha256(str(first).encode("utf-8")).hexdigest()[:8]
        with self.copy(first):
            said = autostart.on("server")
        self.assertIn(f'"JobOS server {digest}"', said)
        self.assertEqual(self.registry.keys, {RUN: {
            f"JobOS server {digest}": f'"{self.pythonw}" -P -m jobos --home "{first}" server run'}})
        self.assertEqual(self.started, [
            [self.pythonw, "-P", "-m", "jobos", "--home", str(first), "server", "run"]])

    def test_two_copies_leave_each_others_values_and_roles_alone(self):
        first = self.tmp / "first"
        digest = hashlib.sha256(str(first).encode("utf-8")).hexdigest()[:8]
        with self.copy(first):
            theirs = self.server_runs()
            self.recorder_runs()
            for role in autostart.ROLES:
                self.without_a_terminal(role)
                autostart.on(role)
        for role in autostart.ROLES:
            autostart.on(role)
        with mock.patch.object(windows, "request_stop") as asked:
            for role in autostart.ROLES:
                self.assertIn("is removed", autostart.off(role))
        self.assertEqual(sorted(self.registry.keys[RUN]),
                         [f"JobOS client {digest}", f"JobOS server {digest}"])
        asked.assert_not_called()
        self.assertTrue(theirs.is_alive(), "the other copy's server was ended")
        with self.copy(first):
            self.assertIsNotNone(running.find(paths.dirs()))
    def test_what_the_registry_refuses_is_said(self):
        self.registry.refuses = True
        with self.assertRaises(autostart.Failed) as failed:
            autostart.on("server")
        self.assertIn("Access is denied", str(failed.exception))
        self.assertIn('"JobOS server"', str(failed.exception))
        self.assertEqual(self.started, [])
        code, out, err = self.run_command("server", "autostart", "on")
        self.assertEqual((code, out), (1, ""))
        self.assertTrue(err.startswith("jobos: "), err)
        self.assertFalse(autostart.status("server")["installed"], "asking does not fail")

    def test_a_role_that_does_not_run_is_started_by_its_entry_where_it_has_one(self):
        self.assertStartedByItsEntry("server")

    def test_status_says_whether_the_value_is_there_and_whether_the_role_runs(self):
        found = autostart.status("client")
        self.assertEqual((found["installed"], found["running"], found["how"]), (
            False, False, 'the value "JobOS client" of the registry key HKCU\\' + RUN))
        self.assertEqual(self.registry.keys, {}, "asking makes no key")
        autostart.on("client")
        self.recorder_runs()
        found = autostart.status("client")
        self.assertEqual((found["installed"], found["running"]), (True, True))


class Way:
    """A stand-in for a system's way of starting a role at login. It notes how it was told
    to install its entry, and what it was told when it was asked for its notes."""

    how = "the stand-in's entry"

    def __init__(self, current, active):
        self.is_current, self.is_active = current, active
        self.installs, self.told = [], []

    def ready(self):
        pass

    def current(self):
        return self.is_current

    def active(self):
        return self.is_active

    def install(self, start, active):
        self.installs.append((start, active))

    def notes(self, by_hand):
        self.told.append(by_hand)
        return [f"A note on a role that {'a person' if by_hand else 'the entry'} started."]


class WhatOnSaysOfTheRole(unittest.TestCase):
    """`on` in each state it can find, with a stand-in for the system's way. What a way
    notes of a role that its entry started need not be so of one that a person started in a
    terminal, so the way is told which of the two runs now."""

    def on(self, runs, current=False, active=False):
        way = Way(current, active)
        with mock.patch.object(autostart, "_way", lambda role: way), \
                mock.patch.object(autostart, "runs", lambda role: runs), \
                mock.patch.object(autostart, "_refusal", lambda role: None), \
                mock.patch.object(autostart, "_came_up", lambda role: True):
            said = autostart.on("client")
        return way, said.splitlines()

    def test_a_role_that_on_starts_gets_the_notes_on_a_role_of_the_entry(self):
        way, said = self.on(runs=False)
        self.assertEqual((way.installs, way.told), ([(True, False)], [False]))
        self.assertEqual(said, [
            "The stand-in's entry is installed: the recorder starts when you log in.",
            "The recorder was started now.", "A note on a role that the entry started."])

    def test_a_role_of_the_entry_that_on_starts_anew_gets_them_too(self):
        """The entry was there, and not as it is installed now. Its role ran, and is started
        again with the entry as it is."""
        way, said = self.on(runs=True, active=True)
        self.assertEqual((way.installs, way.told), ([(True, True)], [False]))
        self.assertEqual(said[1:], ["The recorder was started now.",
                                    "A note on a role that the entry started."])

    def test_the_way_is_told_of_a_role_that_was_started_by_hand_and_left_alone(self):
        way, said = self.on(runs=True, active=False)
        self.assertEqual((way.installs, way.told), ([(False, False)], [True]))
        self.assertEqual(len(said), 3, said)
        self.assertIn("The recorder runs already, started by hand, and was left alone.", said[1])
        self.assertEqual(said[2], "A note on a role that a person started.")

    def test_where_on_changes_nothing_it_gives_no_note(self):
        way, said = self.on(runs=True, current=True, active=True)
        self.assertEqual((way.installs, way.told), ([], []))
        self.assertEqual(said, ["The stand-in's entry is already installed, and the recorder "
                                "runs. Nothing was changed."])


class Elsewhere(Fixture):
    """A system for which JobOS knows no way of starting a program at login."""

    SYSTEM = "sunos5"

    def test_on_and_off_say_how_to_start_by_hand(self):
        for switch in (autostart.on, autostart.off):
            with self.assertRaises(autostart.Unsupported) as refused:
                switch("client")
            self.assertIn("sunos5", str(refused.exception))
            self.assertIn("jobos client run", str(refused.exception))
        self.assertIsNone(self.manager())

    def test_a_role_that_does_not_run_is_started_by_hand(self):
        self.assertEqual(autostart.start_with("client"), describe.BY_HAND)

    def test_status_still_says_whether_the_role_runs(self):
        self.recorder_runs()
        found = autostart.status("client")
        self.assertEqual((found["installed"], found["running"], found["how"]), (False, True, ""))
        self.assertIn("jobos client run", found["detail"])
        self.assertIn("The recorder runs now.", found["detail"])


class Programs(unittest.TestCase):
    def test_the_roles_are_the_server_and_the_client(self):
        self.assertEqual(autostart.ROLES, ("server", "client"))

    @unittest.skipUnless(os.name == "posix", "needs a file that has the right to be run")
    def test_a_tool_is_looked_for_on_the_path_and_nowhere_else(self):
        with tempfile.TemporaryDirectory() as tmp, mock.patch.dict(os.environ, {"PATH": tmp}):
            self.assertIsNone(autostart.program("systemctl"))
            tool = Path(tmp) / "systemctl"
            tool.write_text("#!/bin/sh\n", encoding="utf-8")
            tool.chmod(0o755)
            self.assertEqual(autostart.program("systemctl"), [str(tool)])


if __name__ == "__main__":
    unittest.main()
