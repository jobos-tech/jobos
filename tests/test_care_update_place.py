"""That `jobos update` keeps to the JobOS that it belongs to, in whatever directory uv keeps that
one: uv is told the place, and an install line that a person is given names it.

The directories and uv's receipt are the tests' own. Neither uv nor an install script is run.
"""

import contextlib
import io
import json
import os
import shlex
import subprocess
import sys
import unittest
from unittest import mock

from jobos import network, update
from tests.care_update_support import OLD, Computer
from tests.test_about import receipt

SH = "https://raw.githubusercontent.com/jobos-tech/jobos/main/install.sh"
PS1 = "irm https://raw.githubusercontent.com/jobos-tech/jobos/main/install.ps1 | iex"
MAIN = "https://github.com/jobos-tech/jobos/archive/refs/heads/main.tar.gz"

NOT_FOUND = ("`uv`, with which JobOS is brought up to date, was not found: neither on the PATH nor "
             "where its installer puts it. ")
STAYS = ("This JobOS was installed from one fixed commit, 0123456, and stays at it: `jobos update` "
         "finds nothing newer. ")
OTHER_MEANS = ("After an update by other means, `jobos update --finish` brings everything that "
               "runs or was copied from JobOS in line with it.")


class Place(Computer):
    """uv keeps the tool of these tests in `uv tools`, which is not its usual directory."""

    def setUp(self):
        super().setUp()
        usual = mock.patch.dict(os.environ, {"APPDATA": os.environ["XDG_DATA_HOME"]})
        usual.start()
        self.addCleanup(usual.stop)
        self.tools = self.tool.parent
        self.usual = self.home / ".local" / "share" / "uv" / "tools"
        self.keep(self.tools)

    def keep(self, tools, content=receipt()):
        """Have uv keep its tools in the directory `tools`, and JobOS there with this receipt."""
        tool = tools / "jobos"
        tool.mkdir(parents=True, exist_ok=True)
        (tool / "uv-receipt.toml").write_text(content, encoding="utf-8")
        patch = mock.patch.object(sys, "prefix", str(tool))
        patch.start()
        self.addCleanup(patch.stop)

    @contextlib.contextmanager
    def on(self, system):
        with super().on(system), mock.patch.object(sys, "platform", system):
            yield

    def texts(self):
        """Every text of the command that has the install line in it: without uv, where uv has
        failed and left no JobOS, from one fixed commit, and in the window on Windows."""
        err = io.StringIO()
        with contextlib.redirect_stderr(err):
            update._not_done(self.dirs, {"ends": {}, "copy_records": False}, "Why.")
        window = update._window_lines(["uv"], "python", self.tool, [1], self.tmp / "mark", False)
        return [update._hindrance(update.Found(OLD, None, True, {}, []), False), err.getvalue(),
                update._stays_at("0123456789abcdef"),
                [line.strip() for line in window.splitlines() if "Write-Host" in line]]

    def test_uv_is_told_the_place_whatever_the_terminal_says(self):
        """Also in the usual one: the terminal can name that of another JobOS."""
        notes = self.tmp / "notes"
        code = ("import json, os, sys; notes, *names = sys.argv[1:]; "
                "json.dump([os.environ.get(name) for name in names], open(notes, 'w')); "
                "sys.exit(3)")
        for tools in (self.tools, self.usual):
            self.keep(tools)
            with self.on("linux"), mock.patch.dict(os.environ, {
                    "UV_TOOL_DIR": "/another", "UV_TOOL_BIN_DIR": "/another/bin", "KEPT": "yes"}):
                status = update._ask_uv([sys.executable, "-c", code, str(notes),
                                         "UV_TOOL_DIR", "UV_TOOL_BIN_DIR", "KEPT"])
            self.assertEqual(json.loads(notes.read_text()), [str(tools), "/opt/bin", "yes"])
            self.assertEqual(status, 3)

    def test_uv_is_told_to_trust_what_the_system_trusts(self):
        """In the terminal and in the window, unless the person has told it something else."""
        code = ("import os, sys; sys.exit(0 if all(os.environ.get(name) == sys.argv[2] "
                "for name in sys.argv[1].split()) else 3)")
        with mock.patch.dict(os.environ):
            for name in network.UV_STORE:
                os.environ.pop(name, None)
            with self.on("linux"):
                self.assertEqual(update._ask_uv([
                    sys.executable, "-c", code, "UV_SYSTEM_CERTS UV_NATIVE_TLS", "true"]), 0)
                self.assertEqual(update._ask_uv([
                    sys.executable, "-c", code, "UV_TLS_CA_STORE", "system,bundled"]), 0)
            told = "$env:UV_SYSTEM_CERTS = 'true'"
            with self.on("win32"):
                lines = update._window_lines(["uv"], "python", self.tool, [1], self.tmp, False)
                self.assertIn(told, lines.splitlines()[:5])
                os.environ["UV_TLS_CA_STORE"] = "bundled"
                lines = update._window_lines(["uv"], "python", self.tool, [1], self.tmp, False)
                self.assertNotIn(told, lines)

    def test_the_window_tells_uv_the_place_right_after_its_mark(self):
        for tools in (self.tools, self.usual):
            self.keep(tools, receipt().replace("/opt/bin/jobos", "C:/bin/jobos.exe"))
            with self.on("win32"):
                lines = update._window_lines(["uv"], "python", self.tool, [1], self.tmp, False)
            self.assertEqual(lines.splitlines()[:3], [
                f"try {{ $mark = [IO.File]::Open('{self.tmp}', 'Create', 'Write', 'Read') }} "
                f"catch {{ Set-Content -LiteralPath '{self.tmp}' -Value $PID }}",
                f"$env:UV_TOOL_DIR = '{tools}'", "$env:UV_TOOL_BIN_DIR = 'C:\\bin'"])

    def test_in_the_usual_place_the_install_line_names_it_to_a_terminal_that_names_another(self):
        self.keep(self.usual)
        plain = f"curl -LsSf {SH} | sh"
        with self.on("linux"):
            self.assertEqual(update._install_line(), plain)
            with mock.patch.dict(os.environ, {"UV_TOOL_DIR": str(self.tools)}):
                self.assertEqual(update._install_line(), plain.replace("| sh", (
                    f"| UV_TOOL_DIR={shlex.quote(str(self.usual))} UV_TOOL_BIN_DIR=/opt/bin sh")))

    def test_the_install_line_names_the_place(self):
        place = f"UV_TOOL_DIR='{self.tools}' UV_TOOL_BIN_DIR=/opt/bin"
        for system in ("linux", "darwin"):
            with self.on(system):
                self.assertEqual(update._install_line(), f"curl -LsSf {SH} | {place} sh")
                self.assertEqual(update._install_line(MAIN),
                                 f"curl -LsSf {SH} | JOBOS_SOURCE={MAIN} {place} sh")
        with self.on("win32"):
            self.keep(self.tools, receipt().replace("/opt/bin/jobos", "C:/a user's/jobos.exe"))
            place = f"$env:UV_TOOL_DIR = '{self.tools}'\n$env:UV_TOOL_BIN_DIR = 'C:\\a user''s'"
            self.assertEqual(update._install_line(), f"{place}\n{PS1}")
            self.assertEqual(update._install_line(MAIN),
                             f"{place}\n$env:JOBOS_SOURCE = '{MAIN}'\n{PS1}")

    @unittest.skipUnless(os.name == "posix", "needs the shell of Linux or macOS")
    def test_a_shell_gives_the_place_to_the_install_script(self):
        """That runs behind the pipe, and not in the program that fetches it."""
        curl = self.bin / "curl"
        curl.write_text("#!/bin/sh\ncat <<'END'\nprintf '%s\\n' \"$UV_TOOL_DIR\" "
                        "\"$UV_TOOL_BIN_DIR\" \"$JOBOS_SOURCE\"\nEND\n", encoding="utf-8")
        curl.chmod(0o755)
        done = subprocess.run(["sh", "-c", update._install_line(MAIN)], stdin=subprocess.DEVNULL,
                              env={**os.environ, "PATH": f"{self.bin}:/usr/bin:/bin"},
                              capture_output=True, text=True, timeout=60)
        self.assertEqual((done.stdout.splitlines(), done.stderr),
                         ([str(self.tools), "/opt/bin", MAIN], ""))

    def test_what_is_said_around_the_one_line(self):
        with self.on("linux"):
            line = f"    curl -LsSf {SH} | UV_TOOL_DIR='{self.tools}' UV_TOOL_BIN_DIR=/opt/bin sh"
            newest = line.replace("UV_TOOL_DIR", f"JOBOS_SOURCE={MAIN} UV_TOOL_DIR")
            self.assertEqual(self.texts()[:3], [
                f"{NOT_FOUND}The install line installs it, and brings JobOS up to date as well:\n"
                f"{line}\n{OTHER_MEANS}",
                "jobos: Why. The update has ended nothing. The install line brings JobOS up to "
                f"date as well, and installs it anew where uv cannot upgrade it:\n{line}\n"
                f"{OTHER_MEANS}\n",
                f"{STAYS}This line brings the newest one again:\n{newest}"])

    def test_what_is_said_around_the_lines_of_windows(self):
        with self.on("win32"):
            self.keep(self.tools, receipt().replace("/opt/bin/jobos", "C:/bin/jobos.exe"))
            place = (f"    $env:UV_TOOL_DIR = '{self.tools}'\n"
                     "    $env:UV_TOOL_BIN_DIR = 'C:\\bin'\n")
            *said, window = self.texts()
            self.assertEqual(said, [
                f"{NOT_FOUND}These three lines install it, one after the other in PowerShell, and "
                f"bring JobOS up to date as well:\n{place}    {PS1}\n{OTHER_MEANS}",
                "jobos: Why. The update has ended nothing. These three lines bring JobOS up to "
                "date as well, one after the other in PowerShell, and install it anew where uv "
                f"cannot upgrade it:\n{place}    {PS1}\n{OTHER_MEANS}\n",
                f"{STAYS}These four lines bring the newest one again, one after the other in "
                f"PowerShell, and `jobos update --finish` shows them once more:\n{place}"
                f"    $env:JOBOS_SOURCE = '{MAIN}'\n    {PS1}"])
            [at] = [number for number, line in enumerate(window) if line.startswith(
                "Write-Host 'These three lines install it anew, one after the other in Power")]
            self.assertEqual(window[at + 1:at + 5], [
                f"Write-Host '    $env:UV_TOOL_DIR = ''{self.tools}'''",
                "Write-Host '    $env:UV_TOOL_BIN_DIR = ''C:\\bin'''",
                f"Write-Host '    {PS1}'", f"Write-Host '{OTHER_MEANS}'"])
            # Without the path of the command there is one line less.
            self.keep(self.tools, receipt(entrypoints=""))
            self.assertIn("These two lines install it, one after", self.texts()[0])
            self.assertIn("These three lines bring the newest one again,", self.texts()[2])

    def test_in_uvs_usual_place_nothing_that_is_said_changes(self):
        for system in ("linux", "darwin", "win32"):
            with self.on(system):
                self.keep(self.tools, "")
                without = self.texts()
                self.keep(self.usual)
                self.assertEqual(self.texts(), without)
                self.keep(self.tools)
                self.assertNotEqual(self.texts()[0], without[0])


if __name__ == "__main__":
    unittest.main()
