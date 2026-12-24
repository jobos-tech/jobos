"""`jobos server|client autostart on|off|status`, with stand-ins for each system's own tools.

No test here reaches a real service manager. The programs that a way of starting at login
calls are one stand-in script in a temporary directory, and that directory is the whole `PATH`
while a test runs. The account's home and JobOS's directories are temporary too.
"""

import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from jobos import autostart, cli, files, paths
from jobos.client import pairing
from jobos.client.recorder import supervisor
from jobos.server import run, running

PYTHON = sys.executable

FAKE = r'''"""A stand-in for `systemctl` and `loginctl`: the first argument says which.

What a service manager would remember is kept in `manager.json` in the directory that
FAKE_ROOT names: every call, the units that are enabled, those that are active, and the unit
files that were there at each reload. FAKE_FAILS names a verb that is refused,
FAKE_NO_MANAGER makes `systemctl --user` fail as it does in a login without a user manager,
and FAKE_LINGER is what `loginctl` answers.
"""
import json
import os
import sys
from pathlib import Path

root = Path(os.environ["FAKE_ROOT"])
tool, words = sys.argv[1], sys.argv[2:]
store = root / "manager.json"
kept = {"calls": [], "enabled": [], "active": [], "reloads": []}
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
if tool == "systemctl":
    if words[:1] != ["--user"]:
        done(1, complaint="the stand-in serves the user manager only")
    if os.environ.get("FAKE_NO_MANAGER"):
        done(1, complaint="Failed to connect to bus: No medium found")
    verb, unit = words[1], words[-1]
    if verb == fails:
        done(1, said="a line of noise", complaint=f"Failed to {verb} unit: Access denied")
    units = Path(os.environ.get("XDG_CONFIG_HOME") or Path.home() / ".config") / "systemd" / "user"
    if verb == "show-environment":
        done(0, "LANG=C")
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
    if verb == "restart":
        put(kept["active"], unit, True)
        done()
    if verb == "is-enabled":
        done(0 if unit in kept["enabled"] else 1,
             "enabled" if unit in kept["enabled"] else "disabled")
    if verb == "is-active":
        done(0 if unit in kept["active"] else 3,
             "active" if unit in kept["active"] else "inactive")
    done(2, complaint=f"Unknown command verb {verb}.")
if tool == "loginctl":
    linger = os.environ.get("FAKE_LINGER", "no")
    if linger == "unknown":
        done(1, complaint="Failed to get user: No such process")
    done(0, linger)
done(2, complaint=f"no stand-in for {tool}")
'''

QUESTIONS = {"show-environment", "is-enabled", "is-active", "show-user"}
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
        self.fake = self.bin / "fake.py"
        self.fake.write_text(FAKE, encoding="utf-8")
        self.tools = set(self.TOOLS)
        self.home = self.tmp / "account"
        self.home.mkdir()
        self.python = "/opt/jobos/bin/python"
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
                      mock.patch.object(autostart, "program", self.program)):
            patch.start()
            self.addCleanup(patch.stop)
        for name in ("JOBOS_HOME", "FAKE_FAILS", "FAKE_NO_MANAGER", "FAKE_LINGER"):
            os.environ.pop(name, None)

    def program(self, name):
        """The stand-in for a system tool, where this test's `PATH` has that tool."""
        return [PYTHON, str(self.fake), name] if name in self.tools else None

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

    def recorder_runs(self, **more):
        """What a recorder that runs for this copy has written of itself a moment ago."""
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
# The stop signal goes to the main process alone, which ends what it started itself and
# closes its recordings. It has a minute for that.
KillMode=mixed
TimeoutStopSec=60

[Install]
WantedBy=default.target
"""

SERVER, CLIENT = "jobos-server.service", "jobos-client.service"
RELOAD = ["systemctl", "--user", "daemon-reload"]


def systemctl(*words):
    return ["systemctl", "--user", *words]


class Systemd(Fixture):
    """Linux: a systemd user unit."""

    def unit(self, name):
        return self.home / ".config" / "systemd" / "user" / name

    def test_on_writes_the_unit_reloads_and_enables_it_with_a_start(self):
        said = autostart.on("client")
        self.assertEqual(self.unit(CLIENT).read_text(encoding="utf-8"), UNIT.format(
            noun="recorder", command="/opt/jobos/bin/python -m jobos client run"))
        self.assertEqual(self.changes(), [RELOAD, systemctl("enable", "--now", CLIENT)])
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
            noun="server", command="/opt/jobos/bin/python -m jobos server run"))
        self.assertFalse(self.unit(CLIENT).exists())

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

    def test_off_stops_the_unit_removes_it_and_reloads(self):
        autostart.on("client")
        said = autostart.off("client")
        self.assertFalse(self.unit(CLIENT).exists())
        self.assertEqual(self.changes()[2:], [systemctl("disable", "--now", CLIENT), RELOAD])
        found = self.manager()
        self.assertEqual(found["reloads"][-1], [], "the file was gone when systemd looked")
        self.assertEqual((found["enabled"], found["active"]), ([], []))
        self.assertIn("jobos-client.service is removed", said)
        self.assertIn("no longer starts when you log in", said)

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
        self.assertIn(f"ExecStart=/opt/jobos/bin/python -m jobos --home {quoted} server run\n",
                      self.unit(named).read_text(encoding="utf-8"))
        self.assertFalse(self.unit(SERVER).exists(), "the copy without a home of its own")
        self.assertEqual(self.changes()[-1], systemctl("enable", "--now", named))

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
        self.assertIn(r'ExecStart="/opt/my tools/100%%/the \"new\" one/python" -m jobos client run',
                      lines)

    def test_each_word_is_written_so_that_systemd_reads_it_back_unchanged(self):
        for word, written in (
                ("/opt/jobos-1.0/bin/python_3", "/opt/jobos-1.0/bin/python_3"),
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
            self.assertIn("`systemctl --user enable --now jobos-server.service` failed",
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

    def test_a_server_that_a_person_started_is_not_started_a_second_time(self):
        self.server_runs()
        said = autostart.on("server")
        self.assertEqual(self.changes(), [RELOAD, systemctl("enable", SERVER)])
        self.assertEqual(self.manager()["active"], [])
        self.assertIn("jobos-server.service is installed", said)
        self.assertIn("was started another way and was left alone", said)
        self.assertIn("at the next login", said)
        self.assertIn("run `jobos server autostart on` again", said)
        self.assertNotIn("was started now", said)

        # While it still runs, a second `on` finds nothing to do.
        before = self.changes()
        self.assertIn("already installed", autostart.on("server"))
        self.assertEqual(self.changes(), before)

        # Once the person has stopped it, `on` lets the unit start it.
        self.assertIs(running.stop(paths.dirs()), True)
        self.assertIn("was started now", autostart.on("server"))
        self.assertEqual(self.changes()[len(before):], [systemctl("enable", "--now", SERVER)])
        self.assertEqual(self.manager()["active"], [SERVER])

    def test_a_recorder_that_a_person_started_is_not_started_a_second_time(self):
        self.recorder_runs()
        said = autostart.on("client")
        self.assertEqual(self.changes(), [RELOAD, systemctl("enable", CLIENT)])
        self.assertIn("run `jobos client autostart on` again", said)

    def test_a_recorder_that_the_unit_runs_is_not_taken_for_a_persons(self):
        """After a change of the unit's text the entry is installed anew while its own
        recorder runs. That recorder is the unit's, and is started again with the new text."""
        autostart.on("client")
        self.recorder_runs()
        self.unit(CLIENT).write_text("[Unit]\nDescription=an older text\n", encoding="utf-8")
        said = autostart.on("client")
        self.assertEqual(self.unit(CLIENT).read_text(encoding="utf-8"), UNIT.format(
            noun="recorder", command="/opt/jobos/bin/python -m jobos client run"))
        self.assertEqual(self.changes()[2:], [RELOAD, systemctl("enable", "--now", CLIENT),
                                              systemctl("restart", CLIENT)])
        self.assertIn("was started now", said)

    def test_a_status_file_that_no_running_recorder_wrote_does_not_count(self):
        ago = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime(time.time() - 300))
        stopped = {"video": {"state": "stopped"}, "audio": {"state": "stopped"}}
        cases = [{"written_at": ago}, stopped]
        if sys.platform != "win32":
            # Where a process's start can be read, a number that another program has by now
            # is told from the recorder's.
            cases.append({"started": "another moment"})
        for said in cases:
            with self.subTest(said):
                self.recorder_runs(**said)
                self.assertFalse(autostart.status("client")["running"])
        self.recorder_runs()
        self.assertTrue(autostart.status("client")["running"], "the control")

    def test_a_unit_that_was_disabled_by_hand_is_not_installed_and_on_enables_it(self):
        autostart.on("client")
        self.tool("systemctl", "--user", "disable", "--now", CLIENT)
        self.assertFalse(autostart.status("client")["installed"])
        before = self.changes()
        autostart.on("client")
        self.assertEqual(self.changes()[len(before):], [systemctl("enable", "--now", CLIENT)],
                         "the unit's text is as it should be, so nothing is written or reloaded")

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
