"""The install scripts, run with stand-ins for everything they would fetch or run.

`install.sh` and `install.ps1` are run as a person runs them, with a `PATH` that holds
nothing but stand-ins: a `uv` that notes what it is asked, the `jobos` it would have
installed, and what fetches uv's installer. No test reaches the network, and none installs
anything outside its temporary directory.
"""

import http.server
import os
import re
import shutil
import subprocess
import sys
import tempfile
import threading
import unittest
from pathlib import Path
from unittest import mock

from jobos.server import engines

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
SH = shutil.which("sh")
POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")

# The shells `install.sh` is tried with: the system's `sh`, and the two that stand behind
# that name on most computers, where they are installed.
SHELLS = [("sh", [SH])] + [(name, [found, *more]) for name, more in (("dash", []),
                                                                      ("bash", ["--posix"]))
                           if (found := shutil.which(name))]

REPOSITORY = "git+https://github.com/jobos-tech/jobos"

PYTHON = "3.13"
"""The Python that uv is told to install JobOS on."""

STAND_IN = '''"""A stand-in for the programs an install script runs: `uv`, the `jobos` that uv has
installed, what fetches uv's installer, and that installer. Each is a small script of the
program's name that starts this one with the name in front.

Every call is noted in the file STAND_IN_CALLS, a line each. A call that begins with
STAND_IN_FAILS fails.
"""
import os
import shutil
import sys
from pathlib import Path

name, words = sys.argv[1], sys.argv[2:]
call = " ".join([name] + words)
with open(os.environ["STAND_IN_CALLS"], "a", encoding="utf-8") as calls:
    calls.write(call + "\\n")
if os.environ.get("STAND_IN_READS_INPUT"):
    sys.stdin.read()
fails = os.environ.get("STAND_IN_FAILS")
if fails and call.startswith(fails):
    print(f"the stand-in for {name} fails", file=sys.stderr)
    sys.exit(3)
if name in ("curl", "wget"):
    # What was fetched is uv's installer, for a shell: it starts this program as one.
    print('"$STAND_IN_PYTHON" "$STAND_IN_PROGRAM" installer')
elif name == "installer":
    # It brings what is staged, if it is told where to; otherwise it installs nothing.
    target = os.environ.get("STAND_IN_INSTALLS_TO")
    if target:
        Path(target).mkdir(parents=True, exist_ok=True)
        for program in Path(os.environ["STAND_IN_STAGED"]).iterdir():
            shutil.copy2(program, Path(target) / program.name)
elif words[:2] == ["tool", "install"]:
    print("Installed 1 executable: jobos")
elif words[:2] == ["tool", "dir"]:
    print(os.environ["STAND_IN_TOOL_BIN"])
elif name == "jobos":
    print("jobos 0.0.1")
'''


class Stage(unittest.TestCase):
    """A computer for an install script: a home, a `PATH` of stand-ins, and their notes."""

    script = ""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.tmp = Path(tmp.name)
        self.home = self.tmp / "home"
        self.bin = self.tmp / "bin"                 # all that is on the PATH
        self.staged = self.tmp / "staged"           # what uv's installer brings
        self.tools = self.home / ".local" / "bin"   # where uv puts the commands of its tools
        self.source = self.tmp / "source"
        for directory in (self.bin, self.staged, self.tools, self.source):
            directory.mkdir(parents=True)
        self.noted = self.tmp / "calls.txt"
        self.program = self.tmp / "stand_in.py"
        self.program.write_text(STAND_IN, encoding="utf-8")
        self.env = {
            "PATH": str(self.bin), "HOME": str(self.home), "JOBOS_SOURCE": str(self.source),
            "STAND_IN_CALLS": str(self.noted), "STAND_IN_PYTHON": sys.executable,
            "STAND_IN_PROGRAM": str(self.program), "STAND_IN_STAGED": str(self.staged),
            "STAND_IN_TOOL_BIN": str(self.tools)}
        self.stand_in("jobos", self.tools)
        self.install = f"uv tool install --python {PYTHON} --upgrade {self.source}"
        self.installed = [self.install, "uv tool dir --bin", "jobos --version"]

    def stand_in(self, name, directory, noted=None):
        """Put a stand-in for the program `name` into `directory`. Returns its file. Its
        calls are noted under the program's name, or under `noted` where two stand-ins for
        one program have to be told apart."""
        noted = noted or name
        if WINDOWS:
            path = directory / f"{name}.cmd"
            path.write_text(f'@"{sys.executable}" "{self.program}" {noted} %*\n',
                            encoding="mbcs")
        else:
            path = directory / name
            path.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{self.program}" {noted} "$@"\n',
                            encoding="utf-8")
            path.chmod(0o755)
        return path

    def calls(self):
        """What the stand-ins were asked, in order. The notes are then begun anew."""
        if not self.noted.exists():
            return []
        found = self.noted.read_text(encoding="utf-8").splitlines()
        self.noted.unlink()
        return found

    def environment(self, changes):
        """The environment for a run: the stage's own, with `changes`. None takes one out."""
        merged = dict(self.env, **changes)
        return {key: value for key, value in merged.items() if value is not None}

    def assertStopped(self, done, part, calls):
        """The script ended with status 1 and one line of its own, the last, that says
        which step failed; no later step ran, and no way on was named."""
        code, out, err = done
        self.assertEqual(code, 1, err)
        said = [line for line in err.splitlines() if line.startswith("jobos: ")]
        self.assertEqual(len(said), 1, err)
        self.assertIn(part, said[0])
        self.assertEqual(err.splitlines()[-1], said[0])
        self.assertEqual(self.calls(), calls)
        self.assertNotIn("Set this computer up", out)


@unittest.skipUnless(SH and not WINDOWS, "needs a POSIX shell")
class InstallSh(Stage):
    script = "install.sh"
    fetch = "curl -LsSf https://astral.sh/uv/install.sh"

    def setUp(self):
        super().setUp()
        # The script hands uv's installer to `sh`, which it finds on the PATH like any
        # other command.
        os.symlink(SH, self.bin / "sh")

    def run_script(self, shell=(SH,), piped=False, **changes):
        options = {"env": self.environment(changes), "cwd": self.tmp, "capture_output": True,
                   "text": True, "timeout": 60}
        if piped:
            with open(ROOT / self.script, "rb") as script:
                done = subprocess.run(list(shell), stdin=script, **options)
        else:
            done = subprocess.run([*shell, str(ROOT / self.script)], stdin=subprocess.DEVNULL,
                                  **options)
        return done.returncode, done.stdout, done.stderr

    def test_with_uv_there_jobos_is_installed_and_the_way_on_is_named(self):
        self.stand_in("uv", self.bin)
        for name, shell in SHELLS:
            with self.subTest(name):
                code, out, err = self.run_script(shell)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(self.calls(), self.installed)
                self.assertIn(f"Installing JobOS from {self.source}\n", out)
                self.assertIn("Installed: jobos 0.0.1\n", out)
                self.assertIn(f'\n    "{self.tools}/jobos" setup\n', out)
                self.assertIn("`uv tool update-shell`", out)
                self.assertNotIn("Installing uv", out)

    def test_where_the_shell_finds_jobos_its_plain_name_is_given(self):
        self.stand_in("uv", self.bin)
        self.stand_in("jobos", self.bin)
        code, out, err = self.run_script(STAND_IN_TOOL_BIN=str(self.bin))
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith("\n    jobos setup\n"), out)
        self.assertNotIn("update-shell", out)
        self.assertNotIn("new terminal", out)

    def test_another_jobos_on_the_path_is_not_taken_for_the_installed_one(self):
        self.stand_in("uv", self.bin)
        self.stand_in("jobos", self.bin)
        code, out, _ = self.run_script()
        self.assertEqual(code, 0)
        self.assertIn(f'\n    "{self.tools}/jobos" setup\n', out)

    def test_what_is_said_of_a_jobos_that_the_shell_does_not_find_by_its_name(self):
        """`uv tool update-shell` helps where the shell finds uv by its name and not the
        commands of uv's tools. Where it finds neither, as after uv's installer has run in
        it, uv cannot be typed there either, and that installer has seen to the terminals
        that are opened afterward."""
        update = ("This shell does not find the jobos command by its name yet. "
                  "`uv tool update-shell`\n"
                  "puts it on the PATH of terminals that are opened afterward.\n")
        new = ("This shell finds neither jobos nor uv by its name yet. Open a new terminal:\n"
               "uv's installer has put both on the PATH of terminals opened afterward.\n")
        path = f'\n    "{self.tools}/jobos" setup\n\n'
        with self.subTest("uv is on the PATH, and the commands of its tools are not"):
            on_path = self.stand_in("uv", self.bin)
            code, out, err = self.run_script()
            self.assertEqual((code, err), (0, ""))
            self.assertTrue(out.endswith(path + update), out)
        with self.subTest("uv is in the directory of its installer alone"):
            on_path.unlink()
            in_its_own = self.stand_in("uv", self.tools)
            code, out, err = self.run_script()
            self.assertEqual((code, err), (0, ""))
            self.assertTrue(out.endswith(path + new), out)
        with self.subTest("this run installed uv"):
            in_its_own.unlink()
            self.stand_in("curl", self.bin)
            self.stand_in("uv", self.staged)
            code, out, err = self.run_script(STAND_IN_INSTALLS_TO=str(self.tools))
            self.assertEqual((code, err), (0, ""))
            self.assertTrue(out.endswith(path + new), out)
        with self.subTest("uv's installer put uv into a directory of the PATH"):
            (self.tools / "uv").unlink()
            code, out, err = self.run_script(STAND_IN_INSTALLS_TO=str(self.bin))
            self.assertEqual((code, err), (0, ""))
            self.assertTrue(out.endswith(path + update), out)

    def test_without_uv_its_own_installer_is_run_first(self):
        self.stand_in("curl", self.bin)
        self.stand_in("uv", self.staged)
        address = "https://uv.example.com/install.sh"
        for name, shell in SHELLS:
            with self.subTest(name):
                # What the installer brought for the shell before this one is not there.
                (self.tools / "uv").unlink(missing_ok=True)
                code, out, err = self.run_script(shell, JOBOS_UV_INSTALLER=address,
                                                 STAND_IN_INSTALLS_TO=str(self.tools))
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(self.calls(),
                                 [f"curl -LsSf {address}", "installer"] + self.installed)
                said_first = out.split("Installing JobOS")[0]
                self.assertIn("Installing uv first", said_first)
                self.assertIn(address, said_first)
                self.assertIn(f'\n    "{self.tools}/jobos" setup\n', out)

    def test_uv_is_found_where_its_installer_was_told_to_put_it(self):
        self.stand_in("curl", self.bin)
        self.stand_in("uv", self.staged)
        elsewhere = self.tmp / "other bin"
        code, _, err = self.run_script(XDG_BIN_HOME=str(elsewhere),
                                       STAND_IN_INSTALLS_TO=str(elsewhere))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.calls(), [self.fetch, "installer"] + self.installed)

    def test_uv_is_found_on_the_path_if_its_installer_put_it_there(self):
        self.stand_in("curl", self.bin)
        self.stand_in("uv", self.staged)
        code, _, err = self.run_script(STAND_IN_INSTALLS_TO=str(self.bin))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.calls(), [self.fetch, "installer"] + self.installed)

    def test_a_uv_in_uvs_own_directory_is_used_and_nothing_is_fetched(self):
        """An earlier run put uv there. The directory is on the `PATH` only of shells that
        were opened afterward, so a second run in the same terminal, or one from a program
        with a short `PATH`, does not find a `uv` command."""
        self.stand_in("uv", self.tools)
        self.stand_in("curl", self.bin)
        self.stand_in("wget", self.bin)
        for name, shell in SHELLS:
            with self.subTest(name):
                code, out, err = self.run_script(shell)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(self.calls(), self.installed)
                self.assertNotIn("Installing uv", out)
                self.assertIn(f'\n    "{self.tools}/jobos" setup\n', out)

    def test_a_uv_where_its_installer_was_told_to_put_it_is_used_before_the_homes(self):
        elsewhere = self.tmp / "other bin"
        elsewhere.mkdir()
        self.stand_in("uv", elsewhere)
        self.stand_in("uv", self.tools, noted="the-uv-of-the-home")
        self.stand_in("curl", self.bin)
        code, _, err = self.run_script(XDG_BIN_HOME=str(elsewhere))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.calls(), self.installed)

    def test_a_uv_on_the_path_is_used_before_one_in_uvs_own_directory(self):
        self.stand_in("uv", self.bin)
        self.stand_in("uv", self.tools, noted="the-uv-of-the-home")
        code, _, err = self.run_script()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.calls(), self.installed)

    def test_wget_fetches_the_installer_where_there_is_no_curl(self):
        self.stand_in("wget", self.bin)
        self.stand_in("uv", self.staged)
        code, _, err = self.run_script(STAND_IN_INSTALLS_TO=str(self.tools))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.calls(), ["wget -qO- https://astral.sh/uv/install.sh",
                                        "installer"] + self.installed)

    def test_without_a_source_the_public_repository_is_installed(self):
        self.stand_in("uv", self.bin)
        code, out, _ = self.run_script(JOBOS_SOURCE=None)
        self.assertEqual(code, 0)
        self.assertEqual(self.calls()[0],
                         f"uv tool install --python {PYTHON} --upgrade {REPOSITORY}")
        self.assertIn(f"Installing JobOS from {REPOSITORY}\n", out)

    def test_it_runs_the_same_when_it_is_piped_into_a_shell(self):
        """As `curl ... | sh` runs it. The script is then the shell's input, and a program
        that reads its own input, as the stand-ins do here, must not get the rest of it."""
        self.stand_in("uv", self.bin)
        for name, shell in SHELLS:
            with self.subTest(name):
                code, out, err = self.run_script(shell, piped=True, STAND_IN_READS_INPUT="1")
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(self.calls(), self.installed)
                self.assertIn(f'\n    "{self.tools}/jobos" setup\n', out)

    def test_it_stops_where_nothing_can_fetch_uvs_installer(self):
        self.assertStopped(self.run_script(), "neither curl nor wget", [])

    def test_it_stops_when_uvs_installer_cannot_be_fetched(self):
        self.stand_in("curl", self.bin)
        self.assertStopped(self.run_script(STAND_IN_FAILS="curl"),
                           "could not be fetched from https://astral.sh/uv/install.sh",
                           [self.fetch])

    def test_it_stops_when_uvs_installer_fails(self):
        self.stand_in("curl", self.bin)
        self.assertStopped(self.run_script(STAND_IN_FAILS="installer"),
                           "uv's installer from https://astral.sh/uv/install.sh failed",
                           [self.fetch, "installer"])

    def test_it_stops_when_uvs_installer_leaves_no_uv(self):
        self.stand_in("curl", self.bin)
        self.assertStopped(self.run_script(), "uv was installed, but", [self.fetch, "installer"])

    def test_it_stops_when_uv_cannot_install_jobos(self):
        self.stand_in("uv", self.bin)
        self.assertStopped(self.run_script(STAND_IN_FAILS="uv tool install"),
                           f"uv could not install JobOS from {self.source}", [self.install])

    def test_it_stops_when_uv_does_not_say_where_its_commands_are(self):
        self.stand_in("uv", self.bin)
        self.assertStopped(self.run_script(STAND_IN_FAILS="uv tool dir"),
                           "uv did not say where", self.installed[:2])

    def test_it_stops_when_there_is_no_jobos_where_uv_says(self):
        self.stand_in("uv", self.bin)
        empty = self.tmp / "empty"
        empty.mkdir()
        self.assertStopped(self.run_script(STAND_IN_TOOL_BIN=str(empty)),
                           f"no jobos command in {empty}", self.installed[:2])

    def test_it_stops_when_the_installed_jobos_does_not_run(self):
        self.stand_in("uv", self.bin)
        self.assertStopped(self.run_script(STAND_IN_FAILS="jobos"),
                           f"{self.tools}/jobos --version failed", self.installed)


@unittest.skipUnless(POWERSHELL, "needs PowerShell")
class InstallPs1(Stage):
    script = "install.ps1"

    def setUp(self):
        super().setUp()
        # PowerShell needs the rest of its environment. The places in which a program or a
        # home is looked for are the test's, and no proxy stands before this computer.
        ours = ("PATH", "XDG_BIN_HOME", "JOBOS_SOURCE", "JOBOS_UV_INSTALLER", "HTTP_PROXY",
                "HTTPS_PROXY", "ALL_PROXY")
        env = {key: value for key, value in os.environ.items() if key.upper() not in ours}
        env.update(self.env)
        env.update(USERPROFILE=str(self.home), NO_PROXY="127.0.0.1")
        if WINDOWS:
            # What starts a `.cmd` file is found in the system's own directory.
            env["PATH"] = os.pathsep.join(
                [str(self.bin), os.path.join(os.environ["SystemRoot"], "System32")])
            env["HOMEDRIVE"], env["HOMEPATH"] = os.path.splitdrive(str(self.home))
        self.env = env
        self.jobos = str(self.tools / ("jobos.cmd" if WINDOWS else "jobos"))

    def run_script(self, pasted=False, then="", **changes):
        """Run the script as a file, or `pasted`: as `irm ... | iex` evaluates its text in
        the PowerShell a person typed that into, with `then` as what they type next."""
        flags = ["-NoProfile", "-NonInteractive"]
        if WINDOWS:
            flags += ["-ExecutionPolicy", "Bypass"]
        if pasted:
            words = ["-Command", f"Get-Content -Raw -LiteralPath '{ROOT / self.script}' | "
                                 f"Invoke-Expression{then}"]
        else:
            words = ["-File", str(ROOT / self.script)]
        done = subprocess.run([POWERSHELL, *flags, *words], stdin=subprocess.DEVNULL,
                              env=self.environment(changes), cwd=self.tmp,
                              capture_output=True, timeout=300)
        return (done.returncode, done.stdout.decode(errors="replace").replace("\r\n", "\n"),
                done.stderr.decode(errors="replace").replace("\r\n", "\n"))

    def installer(self):
        """Serve a stand-in for uv's installer on this computer. Returns its address; what
        is fetched from it is noted in `self.fetched`."""
        text = "& $env:STAND_IN_PYTHON $env:STAND_IN_PROGRAM installer\nexit $LASTEXITCODE\n"
        fetched = self.fetched = []

        class Handler(http.server.BaseHTTPRequestHandler):
            def do_GET(self):
                fetched.append(self.path)
                body = text.encode("ascii")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def log_message(self, form, *args):
                pass

        server = http.server.ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        thread = threading.Thread(target=server.serve_forever, args=(0.1,))
        thread.start()
        self.addCleanup(thread.join, 10)
        self.addCleanup(server.server_close)
        self.addCleanup(server.shutdown)
        return f"http://127.0.0.1:{server.server_address[1]}/install.ps1"

    def test_with_uv_there_jobos_is_installed_and_the_way_on_is_named(self):
        self.stand_in("uv", self.bin)
        code, out, err = self.run_script()
        self.assertEqual(code, 0, err)
        self.assertNotIn("jobos:", err)
        self.assertEqual(self.calls(), self.installed)
        self.assertIn(f"Installing JobOS from {self.source}\n", out)
        self.assertIn("Installed: jobos 0.0.1\n", out)
        self.assertIn(f'\n    & "{self.jobos}" setup\n', out)
        self.assertIn("`uv tool update-shell`", out)
        self.assertNotIn("Installing uv", out)

    def test_where_powershell_finds_jobos_its_plain_name_is_given(self):
        self.stand_in("uv", self.bin)
        self.stand_in("jobos", self.bin)
        code, out, err = self.run_script(STAND_IN_TOOL_BIN=str(self.bin))
        self.assertEqual(code, 0, err)
        self.assertTrue(out.endswith("\n    jobos setup\n"), out)
        self.assertNotIn("update-shell", out)
        self.assertNotIn("new terminal", out)

    def test_what_is_said_of_a_jobos_that_powershell_does_not_find_by_its_name(self):
        """`uv tool update-shell` helps where PowerShell finds uv by its name and not the
        commands of uv's tools. Where it finds neither, as after uv's installer has run in
        it, uv cannot be typed there either, and that installer has seen to the terminals
        that are opened afterward."""
        update = ("PowerShell does not find the jobos command by its name yet.\n"
                  "`uv tool update-shell` puts it on the PATH of terminals opened afterward.\n")
        new = ("PowerShell finds neither jobos nor uv by its name yet. Open a new terminal:\n"
               "uv's installer has put both on the PATH of terminals opened afterward.\n")
        path = f'\n    & "{self.jobos}" setup\n\n'
        address = self.installer()
        with self.subTest("uv is on the PATH, and the commands of its tools are not"):
            on_path = self.stand_in("uv", self.bin)
            code, out, err = self.run_script(JOBOS_UV_INSTALLER=address)
            self.assertEqual(code, 0, err)
            self.assertTrue(out.endswith(path + update), out)
        with self.subTest("uv is in the directory of its installer alone"):
            on_path.unlink()
            in_its_own = self.stand_in("uv", self.tools)
            code, out, err = self.run_script(JOBOS_UV_INSTALLER=address)
            self.assertEqual(code, 0, err)
            self.assertTrue(out.endswith(path + new), out)
        with self.subTest("this run installed uv"):
            in_its_own.unlink()
            self.stand_in("uv", self.staged)
            code, out, err = self.run_script(JOBOS_UV_INSTALLER=address,
                                             STAND_IN_INSTALLS_TO=str(self.tools))
            self.assertEqual(code, 0, err)
            self.assertTrue(out.endswith(path + new), out)
        self.assertEqual(self.fetched, ["/install.ps1"], "uv's installer ran for the last alone")

    def test_without_uv_its_own_installer_is_run_first(self):
        self.stand_in("uv", self.staged)
        address = self.installer()
        code, out, err = self.run_script(JOBOS_UV_INSTALLER=address,
                                         STAND_IN_INSTALLS_TO=str(self.tools))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.fetched, ["/install.ps1"])
        self.assertEqual(self.calls(), ["installer"] + self.installed)
        said_first = out.split("Installing JobOS")[0]
        self.assertIn("Installing uv first", said_first)
        self.assertIn(address, said_first)
        self.assertIn(f'\n    & "{self.jobos}" setup\n', out)

    def test_uv_is_found_where_its_installer_was_told_to_put_it(self):
        self.stand_in("uv", self.staged)
        elsewhere = self.tmp / "other bin"
        code, _, err = self.run_script(JOBOS_UV_INSTALLER=self.installer(),
                                       XDG_BIN_HOME=str(elsewhere),
                                       STAND_IN_INSTALLS_TO=str(elsewhere))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.calls(), ["installer"] + self.installed)

    def test_a_uv_in_uvs_own_directory_is_used_and_nothing_is_fetched(self):
        """An earlier run put uv there. The directory is on the `PATH` only of terminals
        that were opened afterward, so a second run in the same one finds no `uv`."""
        self.stand_in("uv", self.tools)
        code, out, err = self.run_script(JOBOS_UV_INSTALLER=self.installer())
        self.assertEqual(code, 0, err)
        self.assertEqual(self.fetched, [])
        self.assertEqual(self.calls(), self.installed)
        self.assertNotIn("Installing uv", out)
        self.assertIn(f'\n    & "{self.jobos}" setup\n', out)

    def test_a_uv_where_its_installer_was_told_to_put_it_is_used_before_the_homes(self):
        elsewhere = self.tmp / "other bin"
        elsewhere.mkdir()
        self.stand_in("uv", elsewhere)
        self.stand_in("uv", self.tools, noted="the-uv-of-the-home")
        code, _, err = self.run_script(JOBOS_UV_INSTALLER=self.installer(),
                                       XDG_BIN_HOME=str(elsewhere))
        self.assertEqual(code, 0, err)
        self.assertEqual(self.fetched, [])
        self.assertEqual(self.calls(), self.installed)

    def test_a_uv_on_the_path_is_used_before_one_in_uvs_own_directory(self):
        self.stand_in("uv", self.bin)
        self.stand_in("uv", self.tools, noted="the-uv-of-the-home")
        code, _, err = self.run_script()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.calls(), self.installed)

    def test_without_a_source_the_public_repository_is_installed(self):
        self.stand_in("uv", self.bin)
        code, _, err = self.run_script(JOBOS_SOURCE=None)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.calls()[0],
                         f"uv tool install --python {PYTHON} --upgrade {REPOSITORY}")

    def test_it_runs_the_same_when_its_text_is_evaluated(self):
        self.stand_in("uv", self.bin)
        code, out, err = self.run_script(pasted=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.calls(), self.installed)
        self.assertIn(f'\n    & "{self.jobos}" setup\n', out)

    def test_a_failure_does_not_end_the_powershell_its_text_was_pasted_into(self):
        self.stand_in("uv", self.bin)
        code, out, err = self.run_script(pasted=True, then="; 'It is still there.'",
                                         STAND_IN_FAILS="uv tool install")
        self.assertIn(f"jobos: uv could not install JobOS from {self.source}", err)
        self.assertIn("It is still there.", out)
        self.assertEqual(self.calls(), [self.install])
        self.assertEqual(code, 0, "the status is that of what was typed last")

    def test_it_stops_when_uvs_installer_cannot_be_fetched(self):
        with http.server.ThreadingHTTPServer(("127.0.0.1", 0), None) as closed:
            address = f"http://127.0.0.1:{closed.server_address[1]}/install.ps1"
        self.assertStopped(self.run_script(JOBOS_UV_INSTALLER=address),
                           f"uv's installer from {address} failed", [])

    def test_it_stops_when_uvs_installer_fails(self):
        address = self.installer()
        self.assertStopped(self.run_script(JOBOS_UV_INSTALLER=address,
                                           STAND_IN_FAILS="installer"),
                           f"uv's installer from {address} failed", ["installer"])

    def test_it_stops_when_uvs_installer_leaves_no_uv(self):
        self.assertStopped(self.run_script(JOBOS_UV_INSTALLER=self.installer()),
                           "uv was installed, but", ["installer"])

    def test_it_stops_when_uv_cannot_install_jobos(self):
        self.stand_in("uv", self.bin)
        self.assertStopped(self.run_script(STAND_IN_FAILS="uv tool install"),
                           f"uv could not install JobOS from {self.source}", [self.install])

    def test_it_stops_when_uv_does_not_say_where_its_commands_are(self):
        self.stand_in("uv", self.bin)
        self.assertStopped(self.run_script(STAND_IN_FAILS="uv tool dir"),
                           "uv did not say where", self.installed[:2])

    def test_it_stops_when_there_is_no_jobos_where_uv_says(self):
        self.stand_in("uv", self.bin)
        empty = self.tmp / "empty"
        empty.mkdir()
        self.assertStopped(self.run_script(STAND_IN_TOOL_BIN=str(empty)),
                           f"no jobos command in {empty}", self.installed[:2])

    def test_it_stops_when_the_installed_jobos_does_not_run(self):
        self.stand_in("uv", self.bin)
        self.assertStopped(self.run_script(STAND_IN_FAILS="jobos"),
                           f"{self.jobos} --version failed", self.installed)


class WhatTheScriptsAre(unittest.TestCase):
    """What can be said of the scripts without running them, on every system."""

    def setUp(self):
        self.texts = {name: (ROOT / name).read_text(encoding="utf-8")
                      for name in ("install.sh", "install.ps1")}

    def test_each_begins_with_a_comment_that_says_what_it_does_and_what_it_leaves_alone(self):
        self.assertTrue(self.texts["install.sh"].startswith("#!/bin/sh\n# Installs JobOS"))
        self.assertTrue(self.texts["install.ps1"].startswith("# Installs JobOS"))
        for name, text in self.texts.items():
            with self.subTest(name):
                lines = text.splitlines()
                head = "\n".join(lines[:next(number for number, line in enumerate(lines)
                                             if not line.startswith("#"))])
                for part in ("uv's own installer", "`uv tool install`", "what to run next",
                             "Nothing else is changed", "no package manager is run",
                             "nothing is started", "elevated rights", "first step that fails",
                             "JOBOS_SOURCE", "JOBOS_UV_INSTALLER", REPOSITORY):
                    self.assertIn(part, head)

    def test_each_is_short_and_plain_enough_to_read_before_it_is_run(self):
        for name, text in self.texts.items():
            with self.subTest(name):
                lines = text.splitlines()
                self.assertLess(len(lines), 200)
                self.assertLessEqual(max(map(len, lines)), 100)
                self.assertTrue(text.isascii(), "plain text in every shell's encoding")
                self.assertNotIn("\t", text)
                self.assertNotIn("\r", text)

    def test_neither_runs_a_package_manager_starts_anything_or_asks_for_rights(self):
        for name, text in self.texts.items():
            code = "\n".join(line for line in text.splitlines()
                             if not line.lstrip().startswith("#"))
            for word in ("sudo", "doas", "apt", "apt-get", "dnf", "yum", "pacman", "zypper",
                         "brew", "winget", "choco", "scoop", "systemctl", "launchctl",
                         "schtasks", "Start-Service", "Start-Process", "RunAs"):
                with self.subTest(name, word=word):
                    self.assertNotRegex(code, rf"(?i)(?<![\w-]){re.escape(word)}(?![\w-])")

    def test_both_take_the_same_steps(self):
        for name, text in self.texts.items():
            with self.subTest(name):
                for part in ("tool install --python", "--upgrade", "tool dir --bin", "--version",
                             "jobos setup", "uv tool update-shell", "Open a new terminal:",
                             "uv's installer has put both on the PATH of terminals", REPOSITORY,
                             f"https://astral.sh/uv/{name}", "XDG_BIN_HOME", ".local"):
                    self.assertIn(part, text)

    def test_the_scripts_and_the_line_for_the_recognizer_name_one_python(self):
        """uv is told in three places which Python JobOS is installed on. The recognizer is
        added to an installation without a new environment only while the line that adds
        it names the Python that the scripts installed on."""
        held = {"install.sh": r"^python=(\S+)$", "install.ps1": r'^ *\$python = "([^"]+)"$'}
        for name, shape in held.items():
            with self.subTest(name):
                text = self.texts[name]
                self.assertEqual(re.findall(shape, text, re.MULTILINE), [PYTHON])
                # In no other place, so that no two places of a script can come to differ.
                self.assertEqual(text.count(PYTHON), 1)
                self.assertRegex(text, r'tool install --python "?\$python"? --upgrade ')
        self.assertEqual(engines.PYTHON, PYTHON)
        # The line takes its Python from that constant and holds no number of its own.
        with mock.patch.object(engines, "_importable", lambda name: False), \
                mock.patch.object(engines, "PYTHON", "3.99"):
            self.assertIn("uv tool install --python 3.99 --with ", engines.install_line())

    def test_each_looks_into_uvs_own_directory_before_it_fetches_uvs_installer(self):
        """What a run of a script shows where its shell is installed, held for both on
        every system as far as their text can hold it: the directory is looked into twice,
        and the first time comes before the fetch."""
        for name, look, fetch in (
                ("install.sh", "uv=$(installed_uv)", 'curl -LsSf "$installer"'),
                ("install.ps1", '$uv = Find-Program "uv" $uvDirs', "irm '$installer'")):
            with self.subTest(name):
                code = "\n".join(line for line in self.texts[name].splitlines()
                                 if not line.lstrip().startswith("#"))
                self.assertEqual(code.count(look), 2)
                self.assertEqual(code.count(fetch), 1)
                self.assertLess(code.index(look), code.index(fetch))
                self.assertGreater(code.rindex(look), code.index(fetch))

    def test_the_powershell_script_never_ends_the_powershell_it_is_pasted_into(self):
        """`exit` in text that `iex` evaluates closes the person's window. The script may
        end with a status only where it runs as a file of its own."""
        exits = [line.strip() for line in self.texts["install.ps1"].splitlines()
                 if re.search(r"(?i)(?<![\w-])exit(?![\w-])", line)
                 and not line.lstrip().startswith("#")]
        self.assertEqual(exits, ["if ($PSCommandPath) { exit 1 }"])


if __name__ == "__main__":
    unittest.main()
