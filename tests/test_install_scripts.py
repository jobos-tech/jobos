"""The install scripts, run with stand-ins for everything they would fetch or run.

`install.sh` and `install.ps1` are run as a person runs them, with a `PATH` that holds
nothing but stand-ins: a `uv` that notes what it is asked, the `jobos` it would have
installed, what fetches uv's installer and, where the system matters, the programs that name
it. No test reaches the network, and none installs anything outside its temporary directory.

The stand-in for uv answers as uv 0.12 and uv 0.14 were seen to answer. That shows which
steps a script takes. What uv itself does at each step is not shown here.
"""

import errno
import http.server
import os
import re
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path
from unittest import mock

from jobos import app_control, autostart, network
from jobos.server import engines, text_engines
from tests.account_names import NAMES
from tests.documents import flat, guide, read

ROOT = Path(__file__).resolve().parents[1]
WINDOWS = os.name == "nt"
SH = shutil.which("sh")
POWERSHELL = shutil.which("pwsh") or shutil.which("powershell")

# The shells `install.sh` is tried with: the system's `sh`, and the two that stand behind
# that name on most computers, where they are installed.
SHELLS = [("sh", [SH])] + [(name, [found, *more]) for name, more in (("dash", []),
                                                                      ("bash", ["--posix"]))
                           if (found := shutil.which(name))]

REPOSITORY = "https://github.com/jobos-tech/jobos/archive/refs/heads/main.tar.gz"
"""What a script installs where no source is named: the packed archive of the public
repository's main branch, which uv fetches without Git."""

PYTHON = "3.13"
"""The Python that uv is told to install JobOS on."""

ASKED = ["uv tool dir", "uv tool dir --bin"]
"""What a script asks uv before it installs or upgrades anything: where uv keeps its tools,
and where it puts their commands."""

HAD = ASKED + ["jobos --version"]
"""What a script asks where uv has installed JobOS before: its version as well, which the one
after the run is held against."""

ANEW = "--reinstall-package jobos"
"""What a script tells uv wherever it has uv install or upgrade JobOS: to install the package
of JobOS itself anew. Every commit carries one version of the package, and uv takes a JobOS
of the installed version for what it has fetched."""

UPGRADE = f"uv tool upgrade jobos {ANEW}"

INSTALL = f"uv tool install --python {PYTHON} --upgrade {ANEW} "
"""How every install of a script begins, the first and one over an installed JobOS alike.
The source follows, after `--force` where the installed JobOS does not run."""

UP_TO_DATE = "Bringing the installed JobOS up to date, with what was installed beside it.\n"
"""What a script says before it has uv upgrade a JobOS that is installed."""

FAILED = "uv could not bring JobOS up to date. Installing it anew from {}\n"
"""The one line for an upgrade that failed, with the source that is installed instead."""

NOW = ("Now run this. It starts again what still runs from an older JobOS, and\n"
       "names what does not run, with the line that starts it:\n\n    {} update --finish\n")
"""What a run over a JobOS which was installed says of the way on, whether it was changed or not: a
person can have ended what ran before, and on Windows had to."""

BESIDE = ("\nWhat was installed beside JobOS has to be installed again. Until the\n"
          "recognizers are, no word of a screen or of a call is read. What is recorded\n"
          "by then is read afterward. After the line above, this brings them:\n\n"
          "    {} words install\n")
"""What follows that after an install over a JobOS that had something beside it: uv keeps only what
the command names."""

RECOGNIZERS = ('{ name = "rapidocr", specifier = "==3.10.1" }', '{ name = "onnxruntime" }',
               '{ name = "faster-whisper" }')
"""What `jobos words install` puts beside JobOS, as uv's receipt has it."""

REMOVED = "jobos update --removed"
"""What a script asks the JobOS that it has installed over one that had something beside it: whether
that was more than the recognizers, and what brings it back."""

COMMIT = "0123abc"
"""The commit that a source holds, for a test that needs no other."""

SAME = f"\nJobOS was up to date already: jobos 0.0.1 ({COMMIT})\n"
"""What a run says in the place of the version it installed where the installed JobOS was of that
commit before."""

UNKNOWN = "\nInstalled: jobos 0.0.1\n"
"""What a run says of a version that names no commit, whatever was installed before."""

COMPUTERS = {
    "a Mac without the tools": {"STAND_IN_SYSTEM": "Darwin", "STAND_IN_FAILS": "xcode-select"},
    "a Mac with the tools": {"STAND_IN_SYSTEM": "Darwin"},
    "Linux": {"STAND_IN_SYSTEM": "Linux", "STAND_IN_FAILS": "xcode-select"}}
"""The computers that `install.sh` tells apart, by what their `uname` and their `xcode-select`
answer. The tools are Xcode's command line tools. Linux has no `xcode-select`: a script that
asked for one there would be noted, and would take the computer for a Mac without the tools."""

EMPTY = "/var/empty"
"""The directory that `install.sh` gives uv in DEVELOPER_DIR on a Mac without the tools. It is
part of macOS, and nothing is in it."""


def seeing(calls, directory, program=""):
    """These calls as they are noted where DEVELOPER_DIR is `directory`: for the one `program`
    where that is named, and else for every program."""
    return [f"DEVELOPER_DIR={directory} {call}" if call.startswith(program) else call
            for call in calls]


ENDS = ("client stop", "server stop", "client icon off")
"""What ends each of the three that JobOS starts at login, behind the name of the command."""

IN_THE_WAY = """\
JobOS runs on this computer, and Windows cannot replace a program that
runs. Nothing was changed. This brings JobOS up to date all the same:

    {jobos} update

To use the install line instead:

  1. End the recorder, server and icon:

         {jobos} client stop
         {jobos} server stop
         {jobos} client icon off

     Close every AI agent that was given `jobos mcp`. If `jobos` no longer
     answers, end JobOS's pythonw.exe and python.exe tasks in Task Manager.
  2. Run the install line again.
  3. Start again only what ran before, now and at each login. The icon comes
     with the recorder:

         {jobos} server autostart on
         {jobos} client autostart on

"""
"""What `install.ps1` says where a program runs from the directory of uv's tool. `{jobos}` stands
for what starts the command in that PowerShell: its name, or its path where it has to be that."""

NO_UPDATE = """\
JobOS runs on this computer, and Windows cannot replace a program that
runs. Nothing was changed. To bring JobOS up to date:

""" + IN_THE_WAY[IN_THE_WAY.index("  1. End the recorder"):]
"""And where uv has lost its receipt of that JobOS, which `jobos update` cannot upgrade then."""

STAND_IN = '''"""A stand-in for the programs an install script runs: `uv`, the `jobos` that uv has
installed, what fetches uv's installer, and that installer. Each is a small script of the
program's name that starts this one with the name in front.

Every call is noted in the file STAND_IN_CALLS, a line each. A call that begins with
STAND_IN_FAILS fails, and one whose answer a script reads has written a line by then, which
counts for nothing. Where a program sees the variable DEVELOPER_DIR, that stands in front of
its call, as a shell would have it, and so do those of the variables that STAND_IN_TELLS names
which it sees.

As uv does, the stand-in keeps a tool in a directory of the tool's name, `jobos` in
STAND_IN_TOOLS, with a receipt that an install writes anew and an upgrade leaves as it is. A
file `damaged` in it stands for an environment that uv removed in part. uv upgrades nothing in
such a one or without the receipt, installs over a damaged one only when it is told to force
that, and the `jobos` of such a one does not run, as none does whose directory is gone.

The commands of the tool are the files of STAND_IN_MADE, which uv puts into STAND_IN_TOOL_BIN.
One that is there already and that no receipt speaks of is another program's to uv. It says so,
removes the environment that it has just made, and ends with an error, unless it is told to force
the install.

STAND_IN_SOURCE_HOLDS is the commit that the source holds when uv fetches it. The file
`commit` of the tool holds the commit of the JobOS that is installed, which its `jobos`
names after its version. As uv does for an archive at an address, the stand-in takes a
JobOS that is installed for what the source holds, whatever commit that is, because every
commit carries one version of the package. It installs what the source holds where no JobOS
is installed, where it is told to install the package of JobOS anew, and where it is told
to force the install.

`uname` names the system STAND_IN_SYSTEM. `xcode-select` answers as on a Mac that has the
command line tools, unless it is the call that fails.

STAND_IN_ENDS names what the `jobos` of the installed JobOS ends: words that it is called with
and the number of a process, divided by `=`, and each such pair from the next by `;`.

STAND_IN_REMOVED is what the installed `jobos` says to `update --removed`, and STAND_IN_RECEIPT
the file into which it writes the receipt that it was given there. Without the first it does not
know these words, as an older JobOS does not.

`winget` brings the file STAND_IN_BRINGS, if that is named. `Add-AppxPackage`, a command of
Windows's PowerShell, puts the files of STAND_IN_REGISTERS on the PATH. uv puts the programs of
STAND_IN_SCRIPTS into the environment of the tool. The `python` among them starts JobOS's module for
the command, which leaves the files of STAND_IN_EXCHANGED in the place of `jobos.exe`. An upgrade
writes those of STAND_IN_RENEWS into STAND_IN_TOOL_BIN, as uv does where the number of the version
is another.

Every answer is written in UTF-8, whatever the encoding of the console is, as uv writes its own
on every system. STAND_IN_NOTICE is what stands before the name of a directory in uv's answer.
"""
# A script starts hundreds of these. So only what every Python has loaded is used, but where a
# file is copied or a directory is deleted.
import os
import sys

sys.stdout.reconfigure(encoding="utf-8")
name, words = sys.argv[1], sys.argv[2:]
call = " ".join([name] + words)
directory = os.environ.get("DEVELOPER_DIR")
seen = "" if directory is None else f"DEVELOPER_DIR={directory} "
for each in os.environ.get("STAND_IN_TELLS", "").split():
    seen += f"{each}={os.environ[each]} " if each in os.environ else ""
with open(os.environ["STAND_IN_CALLS"], "a", encoding="utf-8") as calls:
    calls.write(seen + call + "\\n")
if os.environ.get("STAND_IN_READS_INPUT"):
    sys.stdin.read()
fails = os.environ.get("STAND_IN_FAILS")
if fails and call.startswith(fails):
    if call.startswith(("uv tool dir", "jobos")):
        print("a line from before the failure")
    print(f"the stand-in for {name} fails", file=sys.stderr)
    sys.exit(3)
tool = os.path.join(os.environ["STAND_IN_TOOLS"], "jobos")
damaged = os.path.exists(os.path.join(tool, "damaged"))
installed = os.path.join(tool, "commit")
receipt = os.path.join(tool, "uv-receipt.toml")
holds = os.environ.get("STAND_IN_SOURCE_HOLDS", "")
anew = any(words[at:at + 2] == ["--reinstall-package", "jobos"] for at in range(len(words)))


def install():
    with open(installed, "w", encoding="utf-8") as commit:
        commit.write(holds)


def copies(variable, target):
    """Put the files of the directory that this variable names, if it names one, into another."""
    if variable in os.environ:
        import shutil
        os.makedirs(target, exist_ok=True)
        for file in os.scandir(os.environ[variable]):
            shutil.copy2(file.path, os.path.join(target, file.name))


if name in ("curl", "wget"):
    # What was fetched is uv's installer, for a shell: it starts this program as one.
    print('"$STAND_IN_PYTHON" -I -S "$STAND_IN_PROGRAM" installer')
elif name == "installer":
    # It brings what is staged, if it is told where to; otherwise it installs nothing.
    target = os.environ.get("STAND_IN_INSTALLS_TO")
    if target:
        import shutil
        os.makedirs(target, exist_ok=True)
        for program in os.scandir(os.environ["STAND_IN_STAGED"]):
            shutil.copy2(program.path, os.path.join(target, program.name))
elif words[:2] == ["tool", "dir"]:
    print(os.environ.get("STAND_IN_NOTICE", "")
          + os.environ["STAND_IN_TOOL_BIN" if "--bin" in words else "STAND_IN_TOOLS"])
elif words[:2] == ["tool", "upgrade"]:
    if damaged or not os.path.exists(receipt):
        sys.exit("error: Failed to upgrade jobos")
    if anew:
        install()
        print("Modified jobos environment")
    copies("STAND_IN_RENEWS", os.environ["STAND_IN_TOOL_BIN"])
    print("Nothing to upgrade")
elif words[:2] == ["tool", "install"]:
    import shutil
    if damaged and "--force" not in words:
        sys.exit("error: Invalid environment: missing Python executable")
    ours = "--force" in words or os.path.exists(receipt)
    if "--force" in words:
        shutil.rmtree(tool, ignore_errors=True)
    if anew or not os.path.isdir(tool):
        os.makedirs(tool, exist_ok=True)
        install()
    copies("STAND_IN_SCRIPTS", os.path.join(tool, "Scripts"))
    for made in os.scandir(os.environ["STAND_IN_MADE"]):
        command = os.path.join(os.environ["STAND_IN_TOOL_BIN"], made.name)
        if os.path.exists(command) and not ours:
            shutil.rmtree(tool)
            sys.exit(f"error: Executable already exists: {made.name} (use `--force` to overwrite)")
        shutil.copy2(made.path, command)
    with open(receipt, "w", encoding="utf-8") as written:
        written.write('[tool]\\nrequirements = [{ name = "jobos", url = "%s" }]\\n' % words[-1])
    print("Installed 1 executable: jobos")
elif name == "winget":
    if "STAND_IN_BRINGS" in os.environ:
        os.makedirs(os.path.dirname(os.environ["STAND_IN_BRINGS"]), exist_ok=True)
        open(os.environ["STAND_IN_BRINGS"], "w").close()
elif name == "Add-AppxPackage":
    copies("STAND_IN_REGISTERS", os.path.join(os.path.dirname(sys.argv[0]), "bin"))
elif name == "python":
    copies("STAND_IN_EXCHANGED", os.environ["STAND_IN_TOOL_BIN"])
    os.unlink(os.path.join(os.environ["STAND_IN_TOOL_BIN"], "jobos.exe"))
elif name == "cmd":
    print("a line that is the answer to no question")
elif name == "uname":
    print(os.environ["STAND_IN_SYSTEM"])
elif name == "xcode-select":
    print("/Library/Developer/CommandLineTools")
elif name == "another-jobos":
    print("jobos 0.0.1 (7f424b4)")
elif name == "jobos":
    if damaged or not os.path.isdir(tool):
        sys.exit("error: this stand-in is the command of a damaged environment")
    for pair in filter(None, os.environ.get("STAND_IN_ENDS", "").split(";")):
        ends, _, number = pair.partition("=")
        if ends == " ".join(words):
            os.kill(int(number), 15)
            sys.exit()
    if words == ["update", "--removed"]:
        if "STAND_IN_REMOVED" not in os.environ:
            sys.exit("usage: jobos update [-h] [--finish] [--copy-records]")
        with open(os.environ["STAND_IN_RECEIPT"], "w", encoding="utf-8") as given:
            given.write(os.environ["JOBOS_RECEIPT"])
        print(os.environ["STAND_IN_REMOVED"])
        sys.exit()
    commit = ""
    if os.path.exists(installed):
        with open(installed, encoding="utf-8") as file:
            commit = file.read()
    print("jobos 0.0.1" + (f" ({commit})" if commit else ""))
'''


class Stage(unittest.TestCase):
    """A computer for an install script: a home, a `PATH` of stand-ins, and their notes."""

    script = ""

    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        # As the system names it: a program that runs is told by the path of its file.
        self.tmp = Path(tmp.name).resolve()
        self.bin = self.tmp / "bin"                 # all that is on the PATH
        self.staged = self.tmp / "staged"           # what uv's installer brings
        self.made = self.tmp / "made"               # the command that uv makes for JobOS
        self.source = self.tmp / "source"
        for directory in (self.bin, self.staged, self.made, self.source):
            directory.mkdir(parents=True)
        self.noted = self.tmp / "calls.txt"
        self.program = self.tmp / "stand_in.py"
        self.program.write_text(STAND_IN, encoding="utf-8")
        self.env = {
            "PATH": str(self.bin), "JOBOS_SOURCE": str(self.source),
            "STAND_IN_CALLS": str(self.noted), "STAND_IN_PYTHON": sys.executable,
            "STAND_IN_PROGRAM": str(self.program), "STAND_IN_STAGED": str(self.staged),
            "STAND_IN_MADE": str(self.made)}
        self.stand_in("jobos", self.made)
        self.live_in("home")
        self.install = INSTALL + str(self.source)
        self.installed = ASKED + [self.install, "jobos --version"]

    def live_in(self, name):
        """Give the computer an account called `name`, whose home has that name. What uv keeps
        and the commands of its tools lie in the home, as they do by uv's own choice."""
        self.home = self.tmp / name
        self.tools = self.home / ".local" / "bin"   # where uv puts the commands of its tools
        self.kept = self.home / ".local" / "share" / "uv" / "tools"     # where it keeps them
        self.tools.mkdir(parents=True)
        self.noted.unlink(missing_ok=True)          # nothing was asked for this account yet
        self.env.update(HOME=str(self.home), STAND_IN_TOOL_BIN=str(self.tools),
                        STAND_IN_TOOLS=str(self.kept))

    def install_before(self, damaged=False, holds=None, beside=RECOGNIZERS):
        """As after an earlier run: uv keeps a JobOS among its tools, of the commit `holds`
        where one is named, with the packages `beside` it. A `damaged` one is as uv leaves it
        where it could remove its environment in part only."""
        tool = self.kept / "jobos"
        tool.mkdir(parents=True, exist_ok=True)
        # As uv 0.14 writes it: one package in the line of the list, and several in a line each.
        listed = ['{ name = "jobos", url = "https://example.com/jobos.tar.gz" }', *beside]
        listed = "".join(f"\n    {each}," for each in listed) + "\n" if beside else listed[0]
        (tool / "uv-receipt.toml").write_text(
            f'[tool]\nrequirements = [{listed}]\npython = "/opt/python3.13"\nentrypoints = [\n'
            f'    {{ name = "jobos", install-path = "{self.tools.as_posix()}/jobos", '
            'from = "jobos" },\n]\n', encoding="utf-8")
        self.stand_in("jobos", self.tools)
        if holds:
            (tool / "commit").write_text(holds, encoding="utf-8")
        if damaged:
            (tool / "damaged").write_text("", encoding="utf-8")

    def forget(self):
        """Take away the JobOS that uv keeps, so that the next run is a first one."""
        shutil.rmtree(self.kept, ignore_errors=True)
        for command in self.tools.glob("jobos*"):
            command.unlink()

    def stand_in(self, name, directory, noted=None):
        """Put a stand-in for the program `name` into `directory`. Returns its file. Its
        calls are noted under the program's name, or under `noted` where two stand-ins for
        one program have to be told apart."""
        noted = noted or name
        if WINDOWS:
            path = directory / f"{name}.cmd"
            path.write_text(f'@"{sys.executable}" -I -S "{self.program}" {noted} %*\n',
                            encoding="mbcs")
        else:
            path = directory / name
            path.write_text(f'#!/bin/sh\nexec "{sys.executable}" -I -S "{self.program}" {noted} '
                            '"$@"\n', encoding="utf-8")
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

    def told(self, *shell, **changes):
        """What each call of uv is told of the authorities to trust, by the variables that it sees.
        It is the same for every one."""
        self.forget()
        code, _, err = self.run_script(*shell, STAND_IN_TELLS=" ".join(network.UV_STORE), **changes)
        self.assertEqual((code, err), (0, ""))
        calls = [call.split("uv tool ")[0].split() for call in self.calls() if "uv tool " in call]
        self.assertEqual(calls, [calls[0]] * 3)
        return dict(word.split("=") for word in calls[0] if word.startswith("UV_"))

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


class SecondRun:
    """What a script does where uv has installed JobOS before, and that a first run takes
    none of those steps. Both scripts are held to the same steps here, each wherever its
    shell is installed. `call` is what starts the installed `jobos` there."""

    @property
    def last(self):
        """The last words over a JobOS that was installed, in the home that the account has now."""
        return NOW.format(self.call)

    @property
    def beside(self):
        """What stands behind them where something was beside that JobOS and is not any more."""
        return BESIDE.format(self.call)

    def test_a_first_run_says_nothing_of_an_installed_jobos(self):
        self.stand_in("uv", self.bin)
        code, out, err = self.run_script()
        self.assertEqual(code, 0, err)
        self.assertEqual(self.calls(), self.installed)
        self.assertTrue(out.startswith(f"Installing JobOS from {self.source}\n"), out)
        self.assertIn("\nInstalled: jobos 0.0.1\nSet this computer up with:\n", out)
        for words in (UP_TO_DATE, "anew", self.beside, self.last):
            self.assertNotIn(words, out)

    def test_the_version_is_shown_as_the_installed_jobos_gives_it(self):
        """With the commit of the install, by which a person tells the JobOS that was
        installed from the one that still runs."""
        self.stand_in("uv", self.bin)
        code, out, err = self.run_script(STAND_IN_SOURCE_HOLDS="0123abc")
        self.assertEqual(code, 0, err)
        self.assertIn("\nInstalled: jobos 0.0.1 (0123abc)\nSet this computer up with:\n", out)

    def test_a_second_run_brings_what_the_source_holds_by_then(self):
        """Every commit carries one version of the package, and uv takes a JobOS of the
        installed version for what it has fetched unless it is told to install the package
        anew. Without those words a second run fetches the newer source and leaves the
        older JobOS in place."""
        self.stand_in("uv", self.bin)
        self.install_before(holds="0123abc")
        code, out, err = self.run_script(JOBOS_SOURCE=None, STAND_IN_SOURCE_HOLDS="4567def")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.calls(), HAD + [UPGRADE, "jobos --version"])
        self.assertTrue(out.endswith(
            "\nInstalled: JobOS 0.0.1 (4567def), in the place of 0.0.1 (0123abc).\n"
            f"{self.last}"), out)

    def test_an_install_over_an_installed_jobos_brings_what_the_source_holds_by_then(self):
        self.stand_in("uv", self.bin)
        with self.subTest("with a source"):
            self.install_before(holds="0123abc")
            code, out, err = self.run_script(STAND_IN_SOURCE_HOLDS="4567def")
            self.assertEqual(code, 0, err)
            self.assertEqual(self.calls(), HAD + ["jobos --version", self.install,
                                                  "jobos --version", REMOVED])
            self.assertTrue(out.endswith(
                "\nInstalled: JobOS 0.0.1 (4567def), in the place of 0.0.1 (0123abc).\n"
                f"{self.last}{self.beside}"), out)
        with self.subTest("after an upgrade that failed"):
            self.install_before(holds="4567def")
            code, out, err = self.run_script(JOBOS_SOURCE=None, STAND_IN_FAILS=UPGRADE,
                                             STAND_IN_SOURCE_HOLDS="89abcde")
            self.assertEqual(code, 0, err)
            self.assertEqual(self.calls(), HAD + [UPGRADE, "jobos --version",
                                                  INSTALL + REPOSITORY, "jobos --version",
                                                  REMOVED])
            self.assertTrue(out.endswith(
                "\nInstalled: JobOS 0.0.1 (89abcde), in the place of 0.0.1 (4567def).\n"
                f"{self.last}{self.beside}"), out)

    def test_only_a_version_with_its_commit_tells_that_nothing_was_changed(self):
        """An install from a directory or from a clone has no commit in its version, so two
        states of the source give the same one. Whether the older of them still runs is not
        known then, and the commands that bring the new one into use are named."""
        self.stand_in("uv", self.bin)
        for source, beside in ((None, ""), (str(self.source), self.beside)):
            for commit, said in ((COMMIT, SAME + self.last + beside),
                                 ("", UNKNOWN + self.last + beside)):
                with self.subTest(source=source, commit=commit):
                    self.forget()
                    self.install_before(holds=commit)
                    code, out, err = self.run_script(JOBOS_SOURCE=source,
                                                     STAND_IN_SOURCE_HOLDS=commit)
                    self.assertEqual(code, 0, err)
                    self.assertTrue(out.endswith(said), out)

    def test_a_commit_that_only_one_of_the_two_versions_names_is_a_change(self):
        self.stand_in("uv", self.bin)
        for before, after, said in (
                (COMMIT, "", "0.0.1, in the place of 0.0.1 (0123abc)"),
                ("", COMMIT, "0.0.1 (0123abc), in the place of 0.0.1")):
            with self.subTest(before=before, after=after):
                self.forget()
                self.install_before(holds=before)
                code, out, err = self.run_script(JOBOS_SOURCE=None, STAND_IN_SOURCE_HOLDS=after)
                self.assertEqual(code, 0, err)
                self.assertTrue(out.endswith(f"\nInstalled: JobOS {said}.\n{self.last}"), out)

    def test_a_second_run_asks_for_the_upgrade_and_installs_nothing(self):
        self.stand_in("uv", self.bin)
        code, out, err = self.run_script(JOBOS_SOURCE=None, STAND_IN_SOURCE_HOLDS=COMMIT)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.calls(), ASKED + [
            INSTALL + REPOSITORY, "jobos --version"])
        self.assertIn("Set this computer up with:\n", out)
        code, out, err = self.run_script(JOBOS_SOURCE=None, STAND_IN_SOURCE_HOLDS=COMMIT)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.calls(), HAD + [UPGRADE, "jobos --version"])
        self.assertTrue(out.startswith(UP_TO_DATE), out)
        self.assertTrue(out.endswith(SAME + self.last), out)
        for words in ("Installing JobOS", "Set this computer up", "anew", self.beside):
            self.assertNotIn(words, out)

    def test_with_a_source_jobos_is_installed_over_the_installed_one(self):
        self.stand_in("uv", self.bin)
        self.install_before()
        code, out, err = self.run_script()
        self.assertEqual(code, 0, err)
        # The installed `jobos` is asked first whether it runs, and here it does.
        self.assertEqual(self.calls(), HAD + ["jobos --version", self.install,
                                              "jobos --version", REMOVED])
        self.assertTrue(out.startswith(f"Installing JobOS from {self.source}\n"), out)
        self.assertTrue(out.endswith(UNKNOWN + self.last + self.beside), out)
        for words in ("Set this computer up", UP_TO_DATE, "anew"):
            self.assertNotIn(words, out)

    def test_an_upgrade_that_fails_is_said_in_one_line_and_jobos_is_installed_anew(self):
        self.stand_in("uv", self.bin)
        self.install_before(holds=COMMIT)
        code, out, err = self.run_script(JOBOS_SOURCE=None, STAND_IN_FAILS=UPGRADE,
                                         STAND_IN_SOURCE_HOLDS=COMMIT)
        self.assertEqual(code, 0, err)
        self.assertNotIn("jobos: ", err)
        self.assertEqual(self.calls(), HAD + [
            UPGRADE, "jobos --version",
            INSTALL + REPOSITORY, "jobos --version", REMOVED])
        self.assertTrue(out.startswith(UP_TO_DATE + FAILED.format(REPOSITORY)), out)
        self.assertEqual(out.count("could not"), 1, out)
        self.assertTrue(out.endswith(SAME + self.last + self.beside), out)
        self.assertNotIn("Set this computer up", out)

    def test_a_jobos_that_does_not_run_is_replaced_whole(self):
        """uv does not install over an environment that it could remove in part only. It
        is told to force the install there, and nowhere else: where the installed JobOS
        runs, an install that failed would otherwise leave nothing of it."""
        self.stand_in("uv", self.bin)
        forced = INSTALL + "--force "
        with self.subTest("without a source"):
            self.install_before(damaged=True)
            code, out, err = self.run_script(JOBOS_SOURCE=None)
            self.assertEqual(code, 0, err)
            self.assertNotIn("jobos: ", err)
            self.assertNotIn("damaged environment", err, "what the old jobos said is no news")
            self.assertEqual(self.calls(), HAD + [UPGRADE, "jobos --version",
                                                  forced + REPOSITORY, "jobos --version",
                                                  REMOVED])
            self.assertTrue(out.startswith(UP_TO_DATE + FAILED.format(REPOSITORY)), out)
            self.assertTrue(out.endswith(UNKNOWN + self.last + self.beside), out)
        with self.subTest("with a source"):
            self.forget()
            self.install_before(damaged=True)
            code, out, err = self.run_script()
            self.assertEqual(code, 0, err)
            self.assertEqual(self.calls(), HAD + ["jobos --version",
                                                  forced + str(self.source), "jobos --version",
                                                  REMOVED])
            self.assertTrue(out.endswith(UNKNOWN + self.last + self.beside), out)

    def test_a_jobos_that_runs_without_uvs_receipt_is_replaced_whole(self):
        """uv leaves one where it was forced and could not write the command. Installed over
        without a word of force, it would be removed."""
        self.stand_in("uv", self.bin)
        self.install_before(holds=COMMIT)
        (self.kept / "jobos" / "uv-receipt.toml").unlink()
        code, out, err = self.run_script(JOBOS_SOURCE=None, STAND_IN_SOURCE_HOLDS=COMMIT)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.calls(), HAD + [UPGRADE, f"{INSTALL}--force {REPOSITORY}",
                                              "jobos --version"])
        self.assertTrue(out.endswith(SAME + self.last), out)

    def test_it_stops_where_the_install_after_a_failed_upgrade_fails_too(self):
        self.stand_in("uv", self.bin)
        self.install_before(damaged=True)
        self.assertStopped(
            self.run_script(JOBOS_SOURCE=None, STAND_IN_FAILS="uv tool install"),
            f"uv could not install JobOS from {REPOSITORY}",
            HAD + [UPGRADE, "jobos --version",
                   INSTALL + "--force " + REPOSITORY])

    def test_over_an_installed_jobos_the_plain_name_is_given_as_well(self):
        self.stand_in("uv", self.bin)
        self.stand_in("jobos", self.bin)
        self.install_before()
        code, out, err = self.run_script(STAND_IN_TOOL_BIN=str(self.bin))
        self.assertEqual(code, 0, err)
        self.assertTrue(out.endswith(NOW.format("jobos") + BESIDE.format("jobos")), out)

    def test_what_was_beside_jobos_is_spoken_of_only_where_something_was(self):
        """The receipt of the JobOS before says what that is, and the install writes another. One
        that is not there or is no receipt says nothing. `jobos update --finish` goes by what was
        read before."""
        self.stand_in("uv", self.bin)
        receipt = self.kept / "jobos" / "uv-receipt.toml"
        for name, beside, said in (
                ("nothing", (), ""), ("the recognizers", RECOGNIZERS, self.beside),
                ("one of them", RECOGNIZERS[2:], self.beside),
                ("a pass", ('{ name = "jobos-pass-minutes", editable = "/opt/minutes" }',),
                 self.beside),
                ("no receipt", None, ""), ("another file", "\x00 = [", "")):
            with self.subTest(name):
                self.forget()
                self.install_before(beside=beside if isinstance(beside, tuple) else ())
                if beside is None:
                    receipt.unlink()
                elif isinstance(beside, str):
                    receipt.write_text(beside, encoding="utf-8")
                code, out, err = self.run_script()
                self.assertEqual(code, 0, err)
                self.assertNotIn("receipt", err)
                self.assertTrue(out.endswith(UNKNOWN + self.last + said), out)
        with self.subTest("an upgrade, which keeps it"):
            self.install_before()
            code, out, err = self.run_script(JOBOS_SOURCE=None)
            self.assertEqual(code, 0, err)
            self.assertTrue(out.endswith(UNKNOWN + self.last), out)

    def test_a_package_that_somebody_added_is_the_installed_jobos_to_name(self):
        """It reads the receipt of the JobOS before, which the install has replaced, and what it
        says stands in front of the command that starts everything again: on Windows uv can put
        nothing beside a JobOS that runs."""
        self.stand_in("uv", self.bin)
        given = self.tmp / "given.toml"
        theirs = '{ name = "jobos-pass-minutes", directory = "/home/jos\u00e9/minutes" }'
        for case, changes in (("a source is named", {}), ("the upgrade failed", {
                "JOBOS_SOURCE": None, "STAND_IN_FAILS": "uv tool upgrade"})):
            with self.subTest(case):
                self.install_before(beside=(*RECOGNIZERS, theirs))
                before = (self.kept / "jobos" / "uv-receipt.toml").read_text(encoding="utf-8")
                code, out, err = self.run_script(
                    STAND_IN_REMOVED="Run this first:\n\n    uv tool install\n",
                    STAND_IN_RECEIPT=str(given), **changes)
                self.assertEqual(code, 0, err)
                self.assertTrue(out.endswith(
                    f"{UNKNOWN}Run this first:\n\n    uv tool install\n\n{self.last}"), out)
                self.assertEqual(given.read_text(encoding="utf-8").split(), before.split())
                self.assertEqual(self.calls()[-1], REMOVED)

    def test_a_jobos_of_another_program_on_the_path_is_not_taken_for_uvs_tool(self):
        self.stand_in("uv", self.bin)
        self.stand_in("jobos", self.bin, noted="the-jobos-of-another-program")
        code, out, err = self.run_script(JOBOS_SOURCE=None)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.calls(), ASKED + [
            INSTALL + REPOSITORY, "jobos --version"])
        self.assertIn("Set this computer up with:\n", out)
        self.assertNotIn(UP_TO_DATE, out)

    def test_a_file_of_the_tools_name_is_no_installed_jobos(self):
        self.stand_in("uv", self.bin)
        self.kept.mkdir(parents=True)
        (self.kept / "jobos").write_text("", encoding="utf-8")
        self.assertStopped(
            self.run_script(JOBOS_SOURCE=None, STAND_IN_FAILS="uv tool install"),
            f"uv could not install JobOS from {REPOSITORY}",
            ASKED + [INSTALL + REPOSITORY])

    def test_it_stops_when_uv_does_not_say_where_it_keeps_its_tools(self):
        self.stand_in("uv", self.bin)
        self.assertStopped(self.run_script(STAND_IN_FAILS="uv tool dir"),
                           "uv did not say where it keeps its tools", ASKED[:1])


@unittest.skipUnless(SH and not WINDOWS, "needs a POSIX shell")
class InstallSh(SecondRun, Stage):
    script = "install.sh"
    fetch = "curl -LsSf https://astral.sh/uv/install.sh"

    @property
    def call(self):
        return f'"{self.tools}/jobos"'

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
                self.forget()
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

    def test_a_person_with_any_name_installs_jobos_and_brings_it_up_to_date(self):
        """A shell hands the letters of a path on as they came, whatever the encoding of the
        terminal is. The script has to keep the path one word, and the line that it names has to
        start the setup where a person types it. uv lies in the home, where its installer has put
        it and no `PATH` leads to it."""
        for name in NAMES:
            self.live_in(name)
            self.stand_in("uv", self.tools)
            for called, shell in SHELLS:
                with self.subTest(name, shell=called):
                    self.forget()
                    code, out, err = self.run_script(shell)
                    self.assertEqual((code, err), (0, ""))
                    self.assertEqual(self.calls(), self.installed)
                    line, = re.findall(r"^    (.+ setup)$", out, re.MULTILINE)
                    subprocess.run([*shell, "-c", line], env=self.env, check=True, timeout=60,
                                   stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL)
                    self.assertEqual(self.calls(), ["jobos setup"])

                    self.install_before(holds=COMMIT)
                    code, out, err = self.run_script(shell, JOBOS_SOURCE=None,
                                                     STAND_IN_SOURCE_HOLDS=COMMIT)
                    self.assertEqual((code, err), (0, ""))
                    self.assertEqual(self.calls(), HAD + [UPGRADE, "jobos --version"])
                    self.assertTrue(out.endswith(SAME + self.last), out)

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
            self.forget()
            in_its_own = self.stand_in("uv", self.tools)
            code, out, err = self.run_script()
            self.assertEqual((code, err), (0, ""))
            self.assertTrue(out.endswith(path + new), out)
        with self.subTest("this run installed uv"):
            in_its_own.unlink()
            self.forget()
            self.stand_in("curl", self.bin)
            self.stand_in("uv", self.staged)
            code, out, err = self.run_script(STAND_IN_INSTALLS_TO=str(self.tools))
            self.assertEqual((code, err), (0, ""))
            self.assertTrue(out.endswith(path + new), out)
        with self.subTest("uv's installer put uv into a directory of the PATH"):
            (self.tools / "uv").unlink()
            self.forget()
            code, out, err = self.run_script(STAND_IN_INSTALLS_TO=str(self.bin))
            self.assertEqual((code, err), (0, ""))
            self.assertTrue(out.endswith(path + update), out)

    def test_without_uv_its_own_installer_is_run_first(self):
        self.stand_in("curl", self.bin)
        self.stand_in("uv", self.staged)
        address = "https://uv.example.com/install.sh"
        for name, shell in SHELLS:
            with self.subTest(name):
                # What the installer brought for the shell before this one is not there,
                # and nor is what uv installed for it.
                (self.tools / "uv").unlink(missing_ok=True)
                self.forget()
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
                self.forget()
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
        self.assertEqual(self.calls()[2],
                         INSTALL + REPOSITORY)
        self.assertIn(f"Installing JobOS from {REPOSITORY}\n", out)

    def test_it_runs_the_same_when_it_is_piped_into_a_shell(self):
        """As `curl ... | sh` runs it. The script is then the shell's input, and a program
        that reads its own input, as the stand-ins do here, must not get the rest of it."""
        self.stand_in("uv", self.bin)
        for name, shell in SHELLS:
            with self.subTest(name):
                self.forget()
                code, out, err = self.run_script(shell, piped=True, STAND_IN_READS_INPUT="1")
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(self.calls(), self.installed)
                self.assertIn(f'\n    "{self.tools}/jobos" setup\n', out)

    def test_a_second_run_is_the_same_under_each_shell_and_through_a_pipe(self):
        """The script is then the shell's input, and it starts one program more than a
        first run does: the installed `jobos`, which it asks whether it runs."""
        self.stand_in("uv", self.bin)
        forced = INSTALL + f"--force {self.source}"
        for name, shell in SHELLS:
            for piped in (False, True):
                for commit, said in ((COMMIT, SAME + self.last), ("", UNKNOWN + self.last)):
                    with self.subTest(name, piped=piped, commit=commit):
                        self.forget()
                        self.install_before(holds=commit)
                        code, out, err = self.run_script(
                            shell, piped=piped, JOBOS_SOURCE=None, STAND_IN_READS_INPUT="1",
                            STAND_IN_SOURCE_HOLDS=commit)
                        self.assertEqual((code, err), (0, ""))
                        self.assertEqual(self.calls(), HAD + [UPGRADE, "jobos --version"])
                        self.assertTrue(out.endswith(said), out)
                with self.subTest(name, piped=piped, jobos="does not run"):
                    self.forget()
                    self.install_before(damaged=True)
                    code, out, err = self.run_script(shell, piped=piped,
                                                     STAND_IN_READS_INPUT="1")
                    self.assertEqual((code, err), (0, ""))
                    self.assertEqual(self.calls(), HAD + ["jobos --version", forced,
                                                          "jobos --version", REMOVED])
                    self.assertTrue(
                        out.endswith(UNKNOWN + self.last + self.beside), out)

    def name_the_system(self):
        """Put the programs on the `PATH` that tell the script what computer it is on. The
        other tests have none of them: what cannot be told is taken for no Mac, and nothing is
        said of it."""
        self.stand_in("uname", self.bin)
        self.stand_in("xcode-select", self.bin)

    def first_run(self, shell, computer, **changes):
        """Install JobOS on one of the COMPUTERS, as the README's line does it: the script comes
        through a pipe. Returns what the stand-ins were asked."""
        self.forget()
        code, _, err = self.run_script(shell, piped=True, **COMPUTERS[computer], **changes)
        self.assertEqual((code, err), (0, ""))
        return self.calls()

    def test_on_a_mac_without_the_tools_uv_alone_is_given_an_empty_directory(self):
        """uv starts programs of macOS that open a dialog there, which offers to install the
        tools: `python3`, and `install_name_tool` for a Python that it has fetched. Where
        DEVELOPER_DIR names a directory without tools, they end with an error instead. Every
        call of uv is given it, whichever steps the script takes. No other program is: under
        the variable `xcode-select -p` says that the tools are there, and that is what JobOS
        goes by before it builds with them."""
        self.name_the_system()
        self.stand_in("uv", self.staged)
        asked = ["uname -s", "xcode-select -p"]
        mac = dict(COMPUTERS["a Mac without the tools"], STAND_IN_READS_INPUT="1",
                   STAND_IN_INSTALLS_TO=str(self.tools))
        for name, shell in SHELLS:
            for fetch in (self.fetch, "wget -qO- https://astral.sh/uv/install.sh"):
                with self.subTest(name, step="uv is installed, and then JobOS", fetch=fetch):
                    (self.tools / "uv").unlink(missing_ok=True)
                    self.forget()
                    fetches = self.stand_in(fetch.split()[0], self.bin)
                    code, _, err = self.run_script(shell, piped=True, **mac)
                    fetches.unlink()
                    self.assertEqual((code, err), (0, ""))
                    self.assertEqual(self.calls(), [fetch, "installer"] + asked
                                     + seeing(self.installed, EMPTY, "uv "))
            with self.subTest(name, step="JobOS is brought up to date"):
                code, _, err = self.run_script(shell, piped=True, JOBOS_SOURCE=None, **mac)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(self.calls(), asked + seeing(
                    HAD + [UPGRADE, "jobos --version"], EMPTY, "uv "))
            with self.subTest(name, step="JobOS is installed anew after that has failed"):
                self.install_before(damaged=True)
                code, _, err = self.run_script(shell, piped=True, JOBOS_SOURCE=None, **mac)
                self.assertEqual(code, 0, err)
                self.assertEqual(self.calls(), asked + seeing(HAD + [
                    UPGRADE, "jobos --version", INSTALL + "--force " + REPOSITORY,
                    "jobos --version", REMOVED], EMPTY, "uv "))

    def test_on_no_other_computer_is_uv_given_a_directory(self):
        """And only a Mac is asked for the tools."""
        self.name_the_system()
        self.stand_in("uv", self.bin)
        for name, shell in SHELLS:
            with self.subTest(name):
                self.assertEqual(self.first_run(shell, "a Mac with the tools"),
                                 ["uname -s", "xcode-select -p"] + self.installed)
                self.assertEqual(self.first_run(shell, "Linux"), ["uname -s"] + self.installed)

    def test_uv_is_told_to_trust_what_the_system_trusts(self):
        """In the words with which JobOS tells it to later."""
        self.name_the_system()
        self.stand_in("uv", self.bin)
        for name, shell in SHELLS:
            for computer, answers in COMPUTERS.items():
                with self.subTest(name, computer=computer):
                    self.assertEqual(self.told(shell, **answers), network.for_uv(
                        "linux" if computer == "Linux" else "darwin"))

    def test_what_the_person_has_told_uv_stays(self):
        self.name_the_system()
        self.stand_in("uv", self.bin)
        for name, value in (("UV_TLS_CA_STORE", "bundled"), ("UV_SYSTEM_CERTS", "false"),
                            ("UV_NATIVE_TLS", "0")):
            with self.subTest(name):
                self.assertEqual(self.told(**COMPUTERS["Linux"], **{name: value}), {name: value})

    def test_a_directory_that_the_person_has_named_is_passed_on_as_it_is(self):
        """To every program, as the rest of the environment is, and nobody is asked for the
        tools."""
        self.name_the_system()
        self.stand_in("uv", self.bin)
        theirs = "/Applications/Xcode-beta.app/Contents/Developer"
        for name, shell in SHELLS:
            for computer in COMPUTERS:
                with self.subTest(name, computer=computer):
                    self.assertEqual(self.first_run(shell, computer, DEVELOPER_DIR=theirs),
                                     seeing(["uname -s"] + self.installed, theirs))

    def test_an_empty_name_of_a_directory_counts_as_none(self):
        """It names no directory that the person wants to have used. So the Mac is asked for the
        tools as one without the variable is, and where it has them the empty name is passed
        on."""
        self.name_the_system()
        self.stand_in("uv", self.bin)
        calls = ["uname -s", "xcode-select -p"] + self.installed
        for name, shell in SHELLS:
            with self.subTest(name):
                self.assertEqual(
                    self.first_run(shell, "a Mac without the tools", DEVELOPER_DIR=""),
                    [f"DEVELOPER_DIR={EMPTY if call.startswith('uv ') else ''} {call}"
                     for call in calls])
                self.assertEqual(self.first_run(shell, "a Mac with the tools", DEVELOPER_DIR=""),
                                 seeing(calls, ""))

    def test_the_same_is_said_on_every_computer(self):
        """What uv is given is said in the comment at the top of the script, and not at the
        terminal."""
        self.name_the_system()
        self.stand_in("uv", self.bin)
        said = {}
        for computer, answers in COMPUTERS.items():
            self.forget()
            said[computer] = self.run_script(**answers)
        self.assertEqual(said, dict.fromkeys(COMPUTERS, said["Linux"]))
        self.assertEqual(said["Linux"][::2], (0, ""))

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
                           f"uv could not install JobOS from {self.source}", self.installed[:3])

    def test_it_stops_when_uv_does_not_say_where_its_commands_are(self):
        self.stand_in("uv", self.bin)
        self.assertStopped(self.run_script(STAND_IN_FAILS="uv tool dir --bin"),
                           "uv did not say where it puts the commands", self.installed[:2])

    def test_it_stops_when_there_is_no_jobos_where_uv_says(self):
        self.stand_in("uv", self.bin)
        empty = self.tmp / "empty"
        empty.mkdir()
        self.assertStopped(self.run_script(STAND_IN_TOOL_BIN=str(empty),
                                           STAND_IN_MADE=str(empty)),
                           f"no jobos command in {empty}", self.installed[:3])

    def test_it_stops_when_the_installed_jobos_does_not_run(self):
        self.stand_in("uv", self.bin)
        self.assertStopped(self.run_script(STAND_IN_FAILS="jobos"),
                           f"{self.tools}/jobos --version failed", self.installed)


class PowerShellStage(Stage):
    """The computer for `install.ps1`, on which Smart App Control is off or not there."""

    script = "install.ps1"

    @property
    def call(self):
        return f'& "{self.jobos}"'

    def setUp(self):
        super().setUp()
        # PowerShell needs the rest of its environment. The places in which a program or a
        # home is looked for are the test's, and no proxy stands before this computer.
        ours = ("PATH", "XDG_BIN_HOME", "XDG_CACHE_HOME", "XDG_CONFIG_HOME", "XDG_DATA_HOME",
                "XDG_STATE_HOME", "JOBOS_SOURCE", "JOBOS_UV_INSTALLER", "DEVELOPER_DIR",
                "HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", *network.UV_STORE)
        env = {key: value for key, value in os.environ.items() if key.upper() not in ours}
        env.update(self.env)
        env.update(NO_PROXY="127.0.0.1")
        if WINDOWS:
            # What starts a `.cmd` file is found in the system's own directory.
            env["PATH"] = os.pathsep.join(
                [str(self.bin), os.path.join(os.environ["SystemRoot"], "System32")])
        self.env = env
        self.smart_app_control(None)

    def smart_app_control(self, state):
        """`reg`, by which the script reads the state of Smart App Control, answers with this one,
        or with None as on a Windows without it. What it is asked is not noted."""
        said = f"    VerifiedAndReputablePolicyState    REG_DWORD    0x{state}"
        if WINDOWS:
            (self.bin / "reg.cmd").write_text(
                "@exit /b 1\n" if state is None else f"@echo {said}\n", encoding="ascii")
        else:
            (self.bin / "reg").write_text("#!/bin/sh\n" + (
                "exit 1\n" if state is None else f"echo '{said}'\n"), encoding="ascii")
            (self.bin / "reg").chmod(0o755)

    def live_in(self, name):
        super().live_in(name)
        self.env.update(USERPROFILE=str(self.home))
        if WINDOWS:
            drive, path = os.path.splitdrive(str(self.home))
            self.env.update(HOMEDRIVE=drive, HOMEPATH=path)
        self.jobos = str(self.tools / ("jobos.cmd" if WINDOWS else "jobos"))

    def run_script(self, pasted=False, first="", then="", **changes):
        """Run the script as a file, or `pasted`: as `irm ... | iex` evaluates its text in
        the PowerShell a person typed that into, with `then` as what they type next. Either
        way `first` is what stands before it there."""
        flags = ["-NoProfile", "-NonInteractive"]
        if WINDOWS:
            flags += ["-ExecutionPolicy", "Bypass"]
        if pasted:
            words = ["-Command", f"{first}Get-Content -Raw -LiteralPath '{ROOT / self.script}' "
                                 f"| Invoke-Expression{then}"]
        elif first:
            words = ["-Command", f"{first}& '{ROOT / self.script}'; exit $LASTEXITCODE"]
        else:
            words = ["-File", str(ROOT / self.script)]
        done = subprocess.run([POWERSHELL, *flags, *words], stdin=subprocess.DEVNULL,
                              env=self.environment(changes), cwd=self.tmp,
                              capture_output=True, timeout=300)
        return (done.returncode, done.stdout.decode(errors="replace").replace("\r\n", "\n"),
                done.stderr.decode(errors="replace").replace("\r\n", "\n"))

    def run_on_a_console_of_437(self, first="", **changes):
        """Run the pasted script in a PowerShell whose console has the code page 437, as one of
        an English Windows has it. Every PowerShell reads by that what a program writes, also
        away from Windows. Returns the code page of the console afterward, what the script has
        said to the person, and the standard error."""
        said = self.tmp / "said.txt"
        said.unlink(missing_ok=True)
        code, out, err = self.run_script(
            pasted=True,
            first=f"[Console]::OutputEncoding = [Text.Encoding]::GetEncoding(437); {first}"
                  "$said = ",
            # Written down as text: the console of this code page lacks some of the letters.
            then=f" 6>&1; [IO.File]::WriteAllLines('{said}', [string[]]@($said)); "
                 "[Console]::OutputEncoding.CodePage", **changes)
        self.assertEqual(code, 0, err)
        return out.strip(), said.read_text(encoding="utf-8"), err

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

    def program_of_the_tool(self, name="pythonw"):
        """Start a program whose file lies in the directory of uv's tool under this `name`, as
        the server, the recorder and the icon are started from there, and end it with the test.
        It is a copy of a shell of the system, which waits for as long as its input is open, and
        nothing of it is used but that it runs.

        A copy has another name than its program, and not every program runs under another
        name: where the tools of a system are the many names of one file, that file takes
        its name for what it has to be, and a copy of it ends at once. A script that then
        changed everything would be right, and the test wrong. So away from Windows the
        copy has to answer, and the system has to name the copy as the file that the
        process runs, before a script is tried on it. Where no shell does both, the test is
        skipped and says so.

        The copy takes the bytes of its program and the right to run them, and nothing else
        that the file has: macOS keeps a mark on its own shells that no account may give to
        another file."""
        scripts = self.kept / "jobos" / ("Scripts" if WINDOWS else "bin")
        scripts.mkdir(parents=True, exist_ok=True)
        program = scripts / (f"{name}.exe" if WINDOWS else name)
        if WINDOWS:
            shutil.copy(Path(os.environ["SystemRoot"]) / "System32" / "cmd.exe", program)
            running = subprocess.Popen([str(program)], stdin=subprocess.PIPE,
                                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
            self.addCleanup(self.end, running)
            return running
        # Not `sh`: on some systems that is a program which starts another shell in its own
        # place, and the process then runs a file outside the directory.
        for shell in filter(None, map(shutil.which, ("dash", "bash"))):
            shutil.copy(shell, program)
            running = subprocess.Popen([str(program)], stdin=subprocess.PIPE,
                                       stdout=subprocess.PIPE, stderr=subprocess.DEVNULL)
            self.addCleanup(self.end, running)
            if self.answers(running) and self.runs_from(running, program):
                return running
            self.end(running)
            program.unlink()
        self.skipTest("no shell of this system runs as a copy from the directory of the tool")

    def answers(self, running):
        """Whether the shell that was started takes a command and waits for the next: it is
        told to say a word, and the word is waited for. A program that has ended gives the
        end of its output in the word's place."""
        try:
            running.stdin.write(b"echo ready\n")
            running.stdin.flush()
        except OSError:
            return False
        said, output = b"", running.stdout.fileno()
        while not said.endswith(b"\n"):
            if not select.select([output], [], [], 30)[0]:
                return False
            more = os.read(output, 64)
            if not more:
                return False
            said += more
        return said == b"ready\n"

    def runs_from(self, running, program):
        """Whether the system names `program` as the file that the process runs, which is
        what the script goes by. A system that does not say counts as one that names
        another file."""
        try:
            return os.path.samefile(f"/proc/{running.pid}/exe", program)
        except OSError:
            return False

    def end(self, running):
        if running.poll() is None:
            running.kill()
        running.wait(30)
        for pipe in (running.stdin, running.stdout):
            try:
                if pipe is not None:
                    pipe.close()
            except OSError:
                # What was written to a program that had ended already cannot be sent.
                pass


@unittest.skipUnless(POWERSHELL, "needs PowerShell")
class InstallPs1(SecondRun, PowerShellStage):
    def test_nothing_is_changed_while_a_program_runs_from_the_directory_of_the_tool(self):
        """Windows cannot replace a program that runs. Where the server, the recorder or the
        icon runs, uv removes the installed JobOS in part and stops, and no `jobos` command is
        left. So the script looks first, changes nothing, and names what a person can do."""
        self.stand_in("uv", self.bin)
        self.install_before()
        running = self.program_of_the_tool()
        stopped = f"a program of JobOS runs from {self.kept / 'jobos'}, so nothing was changed"
        for source in (None, str(self.source)):
            with self.subTest(source=source):
                done = self.run_script(JOBOS_SOURCE=source)
                self.assertStopped(done, stopped, ASKED)
                self.assertEqual(done[1], IN_THE_WAY.replace("{jobos}", f'& "{self.jobos}"'))
        # Once it has ended, the same line goes through.
        self.end(running)
        code, out, err = self.run_script(JOBOS_SOURCE=None)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.calls(), HAD + [UPGRADE, "jobos --version"])
        self.assertTrue(out.endswith(UNKNOWN + self.last), out)

    def test_an_update_that_cannot_go_on_without_uvs_receipt_is_not_named(self):
        """Each of the two would send the person to the other one."""
        self.stand_in("uv", self.bin)
        self.install_before()
        (self.kept / "jobos" / "uv-receipt.toml").unlink()
        running = self.program_of_the_tool()
        for source in (None, str(self.source)):
            with self.subTest(source=source):
                done = self.run_script(JOBOS_SOURCE=source)
                self.assertStopped(done, f"a program of JobOS runs from {self.kept / 'jobos'}, so "
                                         "nothing was changed", ASKED)
                self.assertEqual(done[1], NO_UPDATE.replace("{jobos}", f'& "{self.jobos}"'))
        # The steps that are named are enough.
        self.end(running)
        code, out, err = self.run_script()
        self.assertEqual(code, 0, err)
        self.assertIn(" --force ", self.calls()[-2])
        self.assertTrue(out.endswith(self.last), out)
        self.assertTrue((self.kept / "jobos" / "uv-receipt.toml").exists())

    def test_the_steps_beside_a_jobos_that_runs_are_enough(self):
        """A person types what the first step names, in the PowerShell that has refused, and runs
        the script again. Each line ends one of the three that JobOS starts at login, and while
        one of them runs the script refuses. PowerShell need not find `jobos` by its name there:
        it does not in the window in which JobOS was installed first."""
        self.stand_in("uv", self.bin)
        for place, call in ((self.tools, f'& "{self.jobos}"'), (self.bin, "jobos")):
            with self.subTest(call):
                self.install_before()
                self.stand_in("jobos", place)
                running = {words: self.program_of_the_tool(f"pythonw{number}")
                           for number, words in enumerate(ENDS)}
                told = {"STAND_IN_TOOL_BIN": str(place), "JOBOS_SOURCE": None, "STAND_IN_ENDS":
                        ";".join(f"{words}={one.pid}" for words, one in running.items())}
                for left in range(len(running), 0, -1):
                    code, out, err = self.run_script(**told)
                    self.assertEqual(code, 1, err)
                    self.assertEqual(out, IN_THE_WAY.replace("{jobos}", call))
                    typed = re.findall(r"^ {9}(\S.*)$", out, re.M)[len(running) - left]
                    done = subprocess.run([POWERSHELL, "-NoProfile", "-Command", typed],
                                          env=self.environment(told), stdin=subprocess.DEVNULL,
                                          capture_output=True, timeout=300)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    running[ENDS[len(running) - left]].wait(30)
                code, out, err = self.run_script(**told)
                self.assertEqual(code, 0, err)
                self.assertTrue(out.endswith(UNKNOWN + NOW.format(call)), out)

    def test_the_receipt_of_the_jobos_before_does_not_stay_in_the_persons_powershell(self):
        self.stand_in("uv", self.bin)
        self.install_before()
        code, out, err = self.run_script(
            pasted=True, then="; \"kept: '$env:JOBOS_RECEIPT'\"", STAND_IN_REMOVED="Run this.",
            STAND_IN_RECEIPT=str(self.tmp / "given.toml"))
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(out.endswith(f"Run this.\n{self.last}kept: ''\n"), out)

    def test_over_a_command_that_is_all_that_is_left_of_jobos_the_install_is_forced(self):
        """uv leaves `jobos.exe` where that runs while uv works, and removes the rest. It then
        takes the file for the command of another program and installs nothing over it. A person
        who runs the install line had JobOS, so what ran before is what it goes on with. What was
        beside it went with the receipt, and `jobos update --finish` says what is missing."""
        self.stand_in("uv", self.bin)
        for source in (None, str(self.source)):
            with self.subTest(source=source):
                self.install_before()
                shutil.rmtree(self.kept)
                code, out, err = self.run_script(JOBOS_SOURCE=source)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(self.calls(), HAD + [
                    f"{INSTALL}--force {source or REPOSITORY}", "jobos --version"])
                self.assertTrue(out.startswith(
                    f"Installing JobOS from {source or REPOSITORY}\n"), out)
                self.assertTrue(out.endswith(UNKNOWN + self.last), out)

    def test_the_command_of_another_jobos_is_left_to_it(self):
        """Two that uv keeps in two directories have one directory for their commands, unless
        a person names another. The one that is there runs, and uv refuses to replace it."""
        self.stand_in("uv", self.bin)
        self.stand_in("jobos", self.tools, noted="another-jobos")
        done = self.run_script(JOBOS_SOURCE=None)
        self.assertStopped(done, f"uv could not install JobOS from {REPOSITORY}",
                           ASKED + ["another-jobos --version", INSTALL + REPOSITORY])

    def test_a_person_with_any_name_gets_to_the_end_of_a_first_run(self):
        """uv names its directories in UTF-8, and PowerShell reads what a program writes by the
        encoding of its console. Where that is an older one, a letter outside ASCII comes out as
        two others, and the path with the name in it names nothing that is there: the person
        then read that there is no `jobos` command, and never how to go on."""
        self.stand_in("uv", self.bin)
        for name in NAMES:
            with self.subTest(name):
                self.live_in(name)
                _, said, err = self.run_on_a_console_of_437()
                self.assertNotIn("jobos: ", err)
                self.assertEqual(self.calls(), self.installed)
                self.assertIn(f'Set this computer up with:\n\n    & "{self.jobos}" setup\n',
                              said.replace("\r\n", "\n"))

    def test_a_second_run_finds_the_jobos_of_a_person_with_any_name(self):
        """It is told by uv's directory for its tools, which lies in the home. Where the path
        was read wrongly, a second run installed JobOS anew and lost what was beside it."""
        self.stand_in("uv", self.bin)
        for name in NAMES:
            with self.subTest(name):
                self.live_in(name)
                self.install_before(holds=COMMIT)
                _, said, err = self.run_on_a_console_of_437(JOBOS_SOURCE=None,
                                                            STAND_IN_SOURCE_HOLDS=COMMIT)
                self.assertNotIn("jobos: ", err)
                self.assertEqual(self.calls(), HAD + [UPGRADE, "jobos --version"])
                self.assertTrue(said.replace("\r\n", "\n").endswith(SAME + self.last), said)

    def test_a_program_that_runs_is_seen_in_the_home_of_a_person_with_any_name(self):
        """The look goes by the path of uv's directory for JobOS as well. Where that was read
        wrongly, uv replaced JobOS under the recorder and the server that ran."""
        self.stand_in("uv", self.bin)
        self.live_in(NAMES[0])
        self.install_before()
        self.program_of_the_tool()
        _, said, err = self.run_on_a_console_of_437(JOBOS_SOURCE=None)
        self.assertIn("jobos: a program of JobOS runs from ", err)
        self.assertIn("Nothing was changed. This brings JobOS up to date all the same:", said)
        self.assertIn(f'& "{self.jobos}" client stop\n', said)
        self.assertEqual(self.calls(), ASKED)

    def test_a_notice_before_the_name_of_a_directory_is_not_taken_for_it(self):
        self.stand_in("uv", self.bin)
        code, _, err = self.run_script(STAND_IN_NOTICE="There is a newer uv.\n")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.calls(), self.installed)

    def test_the_console_has_its_encoding_back_however_the_script_ends(self):
        """It is the person's own PowerShell, in which other programs run afterward."""
        with self.subTest("uv cannot be started"):
            broken = self.bin / ("uv.exe" if WINDOWS else "uv")
            broken.write_bytes(b"no program")
            broken.chmod(0o755)
            after, _, err = self.run_on_a_console_of_437()
            self.assertIn("jobos: ", err)
            self.assertEqual((after, self.calls()), ("437", []))
            broken.unlink()
        self.stand_in("uv", self.bin)
        for fails, calls in (("uv tool dir", 1), ("uv tool dir --bin", 2),
                             ("uv tool install", 3), ("jobos", 4), (None, 4)):
            with self.subTest(fails=fails):
                self.forget()
                after, _, err = self.run_on_a_console_of_437(STAND_IN_FAILS=fails)
                self.assertEqual("jobos: " in err, fails is not None, err)
                self.assertEqual((after, self.calls()), ("437", self.installed[:calls]))

    def test_the_first_answer_in_a_new_window_of_the_ise_is_read_rightly(self):
        """The ISE has a console only once a program of the console has run in it. Before that
        Windows refuses to change the encoding with "The handle is invalid". So a program is run
        that does nothing, and the change is made again. Away from Windows nothing refuses it, so
        what the script makes the encoding with does so here, until a program has run."""
        self.stand_in("uv", self.bin)
        self.stand_in("cmd", self.bin)
        self.live_in(NAMES[0])
        new_window = (f"function New-Object {{ if (-not (Test-Path -LiteralPath '{self.noted}')) "
                      "{ throw 'The handle is invalid.' }; "
                      "Microsoft.PowerShell.Utility\\New-Object @args }; ")
        # A first run: what that program says is no part of uv's answer.
        _, said, err = self.run_on_a_console_of_437(first=new_window)
        self.assertNotIn("jobos: ", err)
        self.assertEqual(self.calls(), ["cmd /c rem", *self.installed])
        self.assertIn(f'    & "{self.jobos}" setup', said)
        # The next one, which has to see that JobOS is installed.
        self.install_before(holds=COMMIT)
        _, said, err = self.run_on_a_console_of_437(first=new_window, JOBOS_SOURCE=None,
                                                    STAND_IN_SOURCE_HOLDS=COMMIT)
        self.assertNotIn("jobos: ", err)
        self.assertEqual(self.calls(), ["cmd /c rem", *HAD, UPGRADE, "jobos --version"])
        self.assertTrue(said.replace("\r\n", "\n").endswith(SAME + self.last), said)

    def test_a_powershell_that_cannot_change_the_encoding_installs_all_the_same(self):
        """Where Windows refuses the change for good, the script goes on without it. As above,
        what the script makes the encoding with refuses here."""
        self.stand_in("uv", self.bin)
        _, said, err = self.run_on_a_console_of_437(
            first="function New-Object { throw 'The handle is invalid.' }; ")
        self.assertNotIn("jobos: ", err)
        self.assertEqual(self.calls(), self.installed)
        self.assertIn(f'    & "{self.jobos}" setup', said)

    def test_the_copy_of_a_program_needs_nothing_of_its_file_but_what_runs_it(self):
        """macOS keeps a mark on its own shells that no account may give to another file,
        so a copy that is to take over all that the file has is refused there. The copy is
        run and nothing more: its bytes and the right to run them are all that is taken."""
        refused = PermissionError(errno.EPERM, "Operation not permitted")
        with mock.patch.object(shutil, "copy2", side_effect=refused):
            running = self.program_of_the_tool()
        self.assertIsNone(running.poll(), "the copy does not run")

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
            self.forget()
            in_its_own = self.stand_in("uv", self.tools)
            code, out, err = self.run_script(JOBOS_UV_INSTALLER=address)
            self.assertEqual(code, 0, err)
            self.assertTrue(out.endswith(path + new), out)
        with self.subTest("this run installed uv"):
            in_its_own.unlink()
            self.forget()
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

    def test_in_the_ise_the_powershell_beside_it_runs_uvs_installer(self):
        """The ISE is a program of its own, which refuses the words that a PowerShell is started
        with: a box came up that said so, and no uv was installed. `Get-Process` answers here as
        it does there."""
        self.stand_in("uv", self.staged)
        first = ("function Get-Process { [pscustomobject]@{ "
                 "Path = 'C:\\missing\\powershell_ise.exe' } }; ")
        if WINDOWS:     # where Windows PowerShell has the program that is meant beside it
            self.enterContext(mock.patch.dict(globals(), POWERSHELL=shutil.which("powershell")))
        else:           # a function that has the path of that program for its name
            first += ("Invoke-Expression ('function ' + (Join-Path $PSHOME 'powershell.exe') + "
                      f"' {{ & \"{POWERSHELL}\" @args }}'); ")
        # Without the directories of modules that a PowerShell 7 may have named to this test:
        # Windows PowerShell can fail to load its own commands from them.
        _, out, err = self.run_script(pasted=True, first=first, PSMODULEPATH=None,
                                      JOBOS_UV_INSTALLER=self.installer(),
                                      STAND_IN_INSTALLS_TO=str(self.tools))
        self.assertNotIn("jobos: ", err)
        self.assertEqual(self.fetched, ["/install.ps1"])
        self.assertEqual(self.calls(), ["installer"] + self.installed)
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
        self.assertEqual(self.calls()[2],
                         INSTALL + REPOSITORY)

    def test_it_runs_the_same_when_its_text_is_evaluated(self):
        self.stand_in("uv", self.bin)
        code, out, err = self.run_script(pasted=True)
        self.assertEqual(code, 0, err)
        self.assertEqual(self.calls(), self.installed)
        self.assertIn(f'\n    & "{self.jobos}" setup\n', out)

    def test_uv_is_told_to_trust_what_windows_trusts(self):
        """As JobOS tells it to later, and what the person has told it stays."""
        self.stand_in("uv", self.bin)
        self.assertEqual(self.told(), network.for_uv("win32"))
        for name, value in (("UV_TLS_CA_STORE", "bundled"), ("UV_SYSTEM_CERTS", "false"),
                            ("UV_NATIVE_TLS", "0")):
            with self.subTest(name):
                self.assertEqual(self.told(**{name: value}), {name: value})

    def test_the_powershell_of_the_person_keeps_none_of_the_words_for_uv(self):
        self.stand_in("uv", self.bin)
        for fails in (None, "uv tool install"):
            for theirs in (None, "false"):
                with self.subTest(fails=fails, theirs=theirs):
                    _, out, _ = self.run_script(
                        pasted=True, STAND_IN_FAILS=fails, UV_SYSTEM_CERTS=theirs,
                        then="; \"left: [$env:UV_SYSTEM_CERTS]\"")
                    self.assertIn(f"left: [{theirs or ''}]", out)

    def test_a_failure_does_not_end_the_powershell_its_text_was_pasted_into(self):
        self.stand_in("uv", self.bin)
        code, out, err = self.run_script(pasted=True, then="; 'It is still there.'",
                                         STAND_IN_FAILS="uv tool install")
        self.assertIn(f"jobos: uv could not install JobOS from {self.source}", err)
        self.assertIn("It is still there.", out)
        self.assertEqual(self.calls(), self.installed[:3])
        self.assertEqual(code, 0, "the status is that of what was typed last")

    def test_it_stops_when_uvs_installer_cannot_be_fetched(self):
        # Bound and never listening, so that nobody answers there and no other test gets the port.
        with socket.socket() as bound:
            bound.bind(("127.0.0.1", 0))
            address = f"http://127.0.0.1:{bound.getsockname()[1]}/install.ps1"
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
                           f"uv could not install JobOS from {self.source}", self.installed[:3])

    def test_it_stops_when_uv_does_not_say_where_its_commands_are(self):
        self.stand_in("uv", self.bin)
        self.assertStopped(self.run_script(STAND_IN_FAILS="uv tool dir --bin"),
                           "uv did not say where it puts the commands", self.installed[:2])

    def test_it_stops_when_there_is_no_jobos_where_uv_says(self):
        self.stand_in("uv", self.bin)
        empty = self.tmp / "empty"
        empty.mkdir()
        self.assertStopped(self.run_script(STAND_IN_TOOL_BIN=str(empty),
                                           STAND_IN_MADE=str(empty)),
                           f"no jobos command in {empty}", self.installed[:3])

    def test_it_stops_when_the_installed_jobos_does_not_run(self):
        self.stand_in("uv", self.bin)
        self.assertStopped(self.run_script(STAND_IN_FAILS="jobos"),
                           f"{self.jobos} --version failed", self.installed)


WINGET = (f"winget install --id Python.Python.{PYTHON} --exact --source winget --scope user "
          "--silent --accept-package-agreements --accept-source-agreements")

REGISTER = "Add-AppxPackage True Microsoft.DesktopAppInstaller_8wekyb3d8bbwe SilentlyContinue"
"""What the script asks of a Windows whose account has no winget yet, and how: without the bar of
PowerShell, which would stay over the first lines of the window until the script has ended."""

REGISTERS = ("function Add-AppxPackage { param([switch] $RegisterByFamilyName, $MainPackage, "
             "$ErrorAction) & $env:STAND_IN_PYTHON -I -S $env:STAND_IN_PROGRAM Add-AppxPackage "
             "$RegisterByFamilyName $MainPackage $ProgressPreference }; ")
"""The stand-in for the command that it asks. PowerShell takes a function before its own."""

EXCHANGE = "python -P -m jobos.app_control"
"""What the script asks of the JobOS that it has installed where Smart App Control is on."""

TRUSTED = """\
Windows runs only programs that it trusts here, or may begin to (Smart App
Control). So JobOS is installed on python.org's Python, which is signed.
"""

BRINGS = f"Installing Python {PYTHON} first, for this account alone, with winget.\n"


@unittest.skipUnless(POWERSHELL, "needs PowerShell")
class SmartAppControl(PowerShellStage):
    """A Windows that runs only programs that it trusts, state 1, or that may begin to, state 2.
    Nobody has signed the Python that uv fetches, nor the `jobos.exe` that it writes."""

    def setUp(self):
        super().setUp()
        self.stand_in("uv", self.bin)
        local, programs = self.home / "AppData" / "Local", self.tmp / "Program Files"
        self.of_the_account = local / "Programs" / "Python" / "Python313" / "python.exe"
        self.of_all = programs / "Python313" / "python.exe"
        self.scripts, self.exchanged, self.refused = (
            self.tmp / name for name in ("scripts", "exchanged", "refused"))
        for directory in (self.scripts, self.exchanged, self.refused):
            directory.mkdir()
        self.stand_in("python", self.scripts)
        self.stand_in("jobos", self.exchanged)
        # No system can start it, so a script that does ends with an error.
        (self.refused / "jobos.exe").write_bytes(b"what uv has written")
        # Windows gives each process that it starts the `ProgramFiles` that `ProgramW6432` names.
        self.env.update({"LOCALAPPDATA": str(local), "STAND_IN_SCRIPTS": str(self.scripts),
                         "STAND_IN_EXCHANGED": str(self.exchanged),
                         "PROGRAMW6432" if WINDOWS else "ProgramFiles": str(programs)})

    def on(self):
        """It is on, and refuses each `jobos.exe` that uv writes from now on."""
        self.smart_app_control(1)
        self.env.update(STAND_IN_MADE=str(self.refused))

    def has(self, python):
        python.parent.mkdir(parents=True, exist_ok=True)
        python.touch()

    def limit(self, day=None):
        """What uv is told of the age of packages: none that is younger than a week."""
        day = day or f"{datetime.now(timezone.utc) - timedelta(days=7):%Y-%m-%d}"
        return f"--exclude-newer {day}T00:00:07Z"

    def holds(self, limit):
        """uv's receipt of the JobOS that is installed has this limit."""
        with open(self.kept / "jobos" / "uv-receipt.toml", "a", encoding="utf-8") as receipt:
            receipt.write(f'\n[tool.options]\nexclude-newer = "{limit}"\n')

    def installs(self, python, *words, source=None):
        return " ".join(["uv tool install --python", str(python), "--upgrade", ANEW, *words,
                         source or str(self.source)])

    def test_jobos_comes_on_the_signed_python_with_a_command_that_windows_runs(self):
        self.stand_in("winget", self.bin)
        self.on()
        code, out, err = self.run_script(STAND_IN_BRINGS=str(self.of_the_account))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.calls(), ASKED + [
            WINGET, self.installs(self.of_the_account, self.limit()), EXCHANGE,
            "jobos --version"])
        self.assertIn(TRUSTED + BRINGS, out)
        self.assertIn(f"\nSet this computer up with:\n\n    {self.call} setup\n", out)
        self.assertFalse((self.tools / "jobos.exe").exists())

    def test_where_it_is_off_everything_is_as_on_a_windows_without_it(self):
        self.stand_in("winget", self.bin)
        self.smart_app_control(0)
        code, out, err = self.run_script()
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.calls(), self.installed)
        self.assertNotIn(TRUSTED, out)

    def test_the_limit_of_a_week_is_given_in_the_years_of_uv(self):
        """A Windows in Thai counts them from another one."""
        self.has(self.of_all)
        self.on()
        code, _, err = self.run_script(
            pasted=True, first="[Threading.Thread]::CurrentThread.CurrentCulture = 'th-TH'; ")
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.calls()[2], self.installs(self.of_all, self.limit()))

    def test_where_it_is_off_the_limit_of_jobos_is_lifted_and_no_other(self):
        """As where Windows has switched it off after the evaluation."""
        self.smart_app_control(0)
        for limit, lifted in (("2026-12-20T00:00:07Z", " --exclude-newer 2999-12-31T00:00:00Z"),
                              ("2026-12-20T00:00:00Z", ""), ("2999-12-31T00:00:00Z", "")):
            with self.subTest(limit):
                self.install_before(holds=COMMIT)
                self.holds(limit)
                code, _, err = self.run_script(JOBOS_SOURCE=None, STAND_IN_SOURCE_HOLDS=COMMIT)
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(self.calls(), HAD + [UPGRADE + lifted, "jobos --version"])

    def test_in_the_evaluation_the_command_stays_as_uv_writes_it_and_runs_once(self):
        """Windows refuses nothing then, and keeps to what it decides about a program that runs."""
        self.stand_in("winget", self.bin)
        self.smart_app_control(2)
        if not WINDOWS:     # which would start this one in the place of the stand-in beside it
            shutil.copy(self.refused / "jobos.exe", self.made)
        code, out, err = self.run_script(STAND_IN_BRINGS=str(self.of_the_account))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.calls(), ASKED + [
            WINGET, self.installs(self.of_the_account, self.limit()), "jobos --version"])
        self.assertIn(TRUSTED + BRINGS, out)

    def test_that_python_is_taken_where_the_computer_has_it_for_the_account_or_for_all(self):
        self.stand_in("winget", self.bin)
        self.on()
        arm = self.of_the_account.parent.with_name("Python313-arm64") / "python.exe"
        for python in (self.of_all, arm, self.of_the_account):
            with self.subTest(python):
                self.forget()
                self.has(python)
                code, out, err = self.run_script()
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(self.calls(), ASKED + [
                    self.installs(python, self.limit()), EXCHANGE, "jobos --version"])
                self.assertIn(TRUSTED, out)
                self.assertNotIn(BRINGS, out)

    def test_without_that_python_it_stops_before_anything_of_jobos_is_there(self):
        self.on()
        said = (f"JobOS needs the Python {PYTHON} of python.org here, and winget could not bring "
                "it. Run the install line again in a few minutes, or install it from "
                "https://www.python.org/downloads/release/python-31317/ first")
        refuses = "function Add-AppxPackage { throw 'Deployment failed.' }; "
        self.assertStopped(self.run_script(first=refuses), said, ASKED)
        self.assertStopped(self.run_script(first=REGISTERS), said, ASKED + [REGISTER])
        self.stand_in("winget", self.bin)
        self.assertStopped(self.run_script(first=REGISTERS), said, ASKED + [WINGET])
        self.assertEqual(list(self.tools.iterdir()), [])

    def test_an_account_that_has_no_winget_yet_is_given_the_one_of_windows(self):
        """Windows does that by itself too, some minutes after the first login."""
        self.on()
        registered = self.tmp / "registered"
        registered.mkdir()
        self.stand_in("winget", registered)
        code, out, err = self.run_script(first=REGISTERS, STAND_IN_REGISTERS=str(registered),
                                         STAND_IN_BRINGS=str(self.of_the_account))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.calls(), ASKED + [
            REGISTER, WINGET, self.installs(self.of_the_account, self.limit()), EXCHANGE,
            "jobos --version"])
        self.assertIn(TRUSTED + BRINGS, out)

    def test_a_jobos_that_answers_is_brought_up_to_date_as_it_is(self):
        """Its programs have run before, and Windows keeps to what it has decided about them. What
        uv chose beside it without the limit of a week can be too new, and is chosen anew."""
        for state, limit, anew in (
                (1, None, True), (2, None, True), (1, "2026-12-20T00:00:07Z", False),
                (2, "2999-12-31T00:00:00Z", True)):
            self.install_before(holds=COMMIT)
            if limit:
                self.holds(limit)
            self.smart_app_control(state)
            code, out, err = self.run_script(JOBOS_SOURCE=None, STAND_IN_SOURCE_HOLDS=COMMIT)
            self.assertEqual((code, err), (0, ""))
            self.assertEqual(self.calls(), HAD + [
                f"{UPGRADE} {self.limit()}{' --reinstall' if anew else ''}", "jobos --version"])
            self.assertTrue(out.startswith(UP_TO_DATE), out)
            self.assertTrue(out.endswith(SAME + NOW.format(self.call)), out)
            self.assertNotIn(TRUSTED, out)

    def test_a_command_that_an_upgrade_has_written_is_exchanged_before_it_is_started(self):
        self.install_before()
        shutil.copytree(self.scripts, self.kept / "jobos" / "Scripts")
        self.on()
        code, _, err = self.run_script(JOBOS_SOURCE=None, STAND_IN_RENEWS=str(self.refused))
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(self.calls(), HAD + [
            f"{UPGRADE} {self.limit()} --reinstall", EXCHANGE, "jobos --version"])

    def test_a_jobos_that_windows_refuses_is_installed_anew_on_the_signed_python(self):
        """As an install line that knew nothing of this has left it. It is started once: Windows
        shows the person a window each time that it refuses a program."""
        self.install_before(beside=())
        self.stand_in("jobos", self.tools, noted="refused-jobos")
        self.has(self.of_all)
        self.on()
        code, out, err = self.run_script(JOBOS_SOURCE=None, STAND_IN_FAILS="refused-jobos")
        self.assertEqual(code, 0, err)
        self.assertEqual(self.calls(), ASKED + [
            "refused-jobos --version", self.installs(
                self.of_all, self.limit(), "--reinstall", "--force", source=REPOSITORY),
            EXCHANGE, "jobos --version"])
        self.assertIn(TRUSTED, out)
        self.assertNotIn(UP_TO_DATE, out)


class WhatTheScriptsAre(unittest.TestCase):
    """What can be said of the scripts without running them, on every system."""

    def setUp(self):
        self.texts = {name: (ROOT / name).read_text(encoding="utf-8")
                      for name in ("install.sh", "install.ps1")}
        # Where the computer of the test judges programs, a line for uv has more words.
        self.enterContext(mock.patch.object(app_control, "state", lambda: 0))

    def head(self, name):
        """The comment at the top of a script, with one blank between two words."""
        lines = self.texts[name].splitlines()
        code = next(number for number, line in enumerate(lines) if not line.startswith("#"))
        return " ".join(" ".join(line.lstrip("#") for line in lines[:code]).split())

    def code(self, name):
        """The text of a script without the lines that are comments."""
        return "\n".join(line for line in self.texts[name].splitlines()
                         if not line.lstrip().startswith("#"))

    def test_each_begins_with_a_comment_that_says_what_it_does_and_what_it_leaves_alone(self):
        self.assertTrue(self.texts["install.sh"].startswith("#!/bin/sh\n# Installs JobOS"))
        self.assertTrue(self.texts["install.ps1"].startswith("# Installs JobOS"))
        for name in self.texts:
            with self.subTest(name):
                head = self.head(name)
                for part in ("uv's own installer", "`uv tool install`", "what to run next",
                             "Nothing else is changed", "no package manager is run",
                             "nothing is started", "elevated rights", "first step that fails",
                             "JOBOS_SOURCE", "JOBOS_UV_INSTALLER", REPOSITORY):
                    self.assertIn(part, head)

    def test_what_uv_is_given_on_a_mac_without_the_tools_is_said_before_a_run(self):
        """The script prints nothing of it, so a person learns it in the comment at the top of
        the script and in the guide: why, what uv is given and what that does, and which warning
        of uv's remains."""
        installing = flat("docs/install.md").split(" ## Installing ")[1].split(" ## ")[0]
        for name, text in (("install.sh", self.head("install.sh")),
                           ("docs/install.md", installing)):
            with self.subTest(name):
                self.assertRegex(text, ".*".join((
                    "On a Mac without Xcode's command line tools", "`python3` of macOS",
                    "`install_name_tool`", "open a dialog", f"DEVELOPER_DIR={EMPTY}",
                    "look for the tools in that empty directory", "error instead",
                    "warning of uv's", "install name of its Python's library",
                    "extensions of Python", "JobOS builds none")))

    def test_one_variable_of_the_environment_is_set_and_it_stands_in_front_of_uv_itself(self):
        """In front of a program it holds for that program alone. In front of a function of the
        script it stays set after the call in some shells, the `sh` of macOS among them, and
        every later program sees it. Other shells take it back, so a run shows this on some
        systems only. The words for the authorities are exported, for every later program, and
        nothing but uv reads them."""
        code = "\n".join(line for line in self.code("install.sh").replace("\\\n", " ").split("\n")
                         if " export UV_" not in line)
        code = " ".join(code.split())
        self.assertEqual(re.findall(r"\b([A-Z][A-Z_]*)=(\S*) (\S+)", code),
                         [("DEVELOPER_DIR", EMPTY, '"$uv"'),
                          ("JOBOS_RECEIPT", "$receipt", '"$jobos"')])

    def test_each_is_short_and_plain_enough_to_read_before_it_is_run(self):
        for name, text in self.texts.items():
            with self.subTest(name):
                lines = text.splitlines()
                self.assertLess(len(lines), {"install.sh": 220, "install.ps1": 300}[name])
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
                if (name, word) == ("install.ps1", "winget"):
                    continue        # for the Python of python.org alone (`SmartAppControl`)
                with self.subTest(name, word=word):
                    self.assertNotRegex(code, rf"(?i)(?<![\w-]){re.escape(word)}(?![\w-])")
        self.assertEqual(re.findall(r"& \$winget (.*?)(?: --exact)", self.code("install.ps1")),
                         ['install --id "Python.Python.$python"'])

    def test_both_take_the_same_steps(self):
        for name, text in self.texts.items():
            with self.subTest(name):
                for part in ("tool install --python", "--upgrade", "tool dir --bin", "--version",
                             "jobos setup", "uv tool update-shell", "Open a new terminal:",
                             "uv's installer has put both on the PATH of terminals", REPOSITORY,
                             f"https://astral.sh/uv/{name}", "XDG_BIN_HOME", ".local",
                             f"tool upgrade jobos {ANEW}", "--force", UP_TO_DATE.strip(),
                             FAILED.format("$from").strip(), NOW.splitlines()[0],
                             *BESIDE.format("$call").splitlines(),
                             SAME.partition(": ")[0].strip()):
                    self.assertIn(part, text)
                # In this order: where uv keeps its tools and their commands, the upgrade
                # of a JobOS that is installed, and the install.
                code = self.code(name)
                steps = [code.index(step) for step in ("tool dir", "tool dir --bin",
                                                       "tool upgrade jobos",
                                                       "tool install --python")]
                self.assertEqual(steps, sorted(set(steps)))

    def test_uv_is_told_to_install_jobos_anew_wherever_it_installs_or_upgrades_it(self):
        """Every commit carries one version of the package. Left to itself, uv fetches a
        newer archive, takes the installed JobOS for it and leaves the older code in
        place. A script has one upgrade and one install, which serves a first install and
        one over an installed JobOS alike, and both carry the words. `--force` stands
        before the source, and only where the script found a JobOS that does not run."""
        install = (r'tool install --python "?\$python"? --upgrade ' + re.escape(ANEW)
                   + r' (\$\{broken:\+--force\} "\$from"|@age @force \$from)( |$)')
        for name in self.texts:
            with self.subTest(name):
                # A command that is broken over two lines is one command.
                code = " ".join(re.sub(r"[\\`]\n", " ", self.code(name)).split())
                self.assertEqual(code.count("tool upgrade "), 1)
                self.assertIn(f"tool upgrade jobos {ANEW}", code)
                self.assertEqual(code.count("tool install "), 1)
                self.assertRegex(code, install)
                self.assertEqual(code.count(ANEW), 2)

    def test_only_the_powershell_script_looks_for_programs_that_run(self):
        """A step that `install.sh` does not take. Windows cannot replace a program that runs:
        where the server, the recorder or the icon runs, uv removes the installed JobOS in
        part and stops, and no `jobos` command is left. So `install.ps1` looks for programs
        that run from the directory of uv's tool before the first command that changes it,
        and changes nothing where it finds one. On the other systems uv replaces the files
        under a running program, and `install.sh` does not look."""
        code = self.code("install.ps1")
        self.assertEqual(code.count("Find-Running"), 2, "defined once and asked once")
        self.assertIn("Get-Process", code)
        asked = code.rindex("Find-Running")
        self.assertGreater(asked, code.index("tool dir"), "uv says first where the tool is")
        for changes in ("tool upgrade jobos", "tool install --python"):
            self.assertLess(asked, code.index(changes))
        for part in ("Windows cannot replace a program that", "$call update`n",
                     "Task Manager", "Run the install line again", "so nothing was changed"):
            self.assertIn(part, code)
        self.assertNotRegex(self.code("install.sh"),
                            r"(?i)Get-Process|(?<![\w-])(ps|pgrep|pidof)(?![\w-])|/proc/")

    def test_the_powershell_script_names_what_ends_each_role_of_jobos(self):
        """All of them run from the directory of the tool, so one that the steps leave out keeps
        the install line from going through however often it is run. Starting the recorder at
        login brings the icon too."""
        code = self.code("install.ps1")
        self.assertEqual(sorted(autostart._WORDS), ["client", "icon", "server"])
        for role, words in autostart._WORDS.items():
            with self.subTest(role):
                self.assertIn(f"$call {words} {'off' if role == 'icon' else 'stop'}", code)
                if role != "icon":
                    self.assertIn(f"$call {words} autostart on", code)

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

    def test_the_guide_gives_its_two_lines_for_uv_with_that_python(self):
        """The line for an install by hand from a clone, and the line that JobOS prints for
        the recognizers where `jobos words install` cannot run it. The guide has it once."""
        self.assertIn(f"\nuv tool install --python {PYTHON} ./jobos\n```\n",
                      read("docs/install.md"))
        with mock.patch.object(engines, "_importable", lambda name: False), \
                mock.patch.object(engines, "_source", lambda: REPOSITORY):
            line = engines.line_for(*text_engines.PACKAGES, engines.PACKAGE)
        self.assertIn(f"\n```\n{line}\n```\n", read("docs/setup.md"))
        self.assertEqual([name for name in guide() if " --with " in read(name)],
                         ["docs/setup.md"])

    def test_the_guide_names_the_accounts_of_windows_for_which_it_was_tried(self):
        self.assertIn("On Windows the install line was tried for accounts whose names have "
                      "accents, Cyrillic letters or an apostrophe.", flat("docs/install.md"))

    def test_the_guide_names_the_upgrade_as_the_scripts_ask_for_it(self):
        self.assertIn(f"`{UPGRADE}`", flat("docs/update.md"))
        self.assertEqual(sum(flat(name).count("uv tool upgrade") for name in guide()), 1,
                         "named once, with all its words")
        for name, text in self.texts.items():
            with self.subTest(name):
                self.assertIn(UPGRADE[len("uv "):], text)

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

    def test_the_powershell_script_reads_the_answer_of_a_program_in_one_place(self):
        """In the function that has the answer read as UTF-8 and puts the encoding of the console
        back. `reg` is asked beside that for one number, which every encoding writes alike. The
        output of every other program that the script starts goes to the person's terminal and is
        not read. Where there is no console, Windows refuses the change and the way back alike, and
        neither stops the script."""
        code = self.code("install.ps1")
        self.assertEqual(re.findall(r"& \$(\w+) ([-@\w]\S* \S+)", code), [
            ("program", "@args |"), ("reg", "query $key"), ("shell", "-NoProfile -ExecutionPolicy"),
            ("uv", "tool upgrade"), ("winget", "install --id"), ("uv", "tool install"),
            ("jobos", "update --removed")])
        self.assertEqual(code.count("[Console]::OutputEncoding = "), 2)
        self.assertIn("try { [Console]::OutputEncoding = $was } catch { }", code)

    def test_the_powershell_script_says_what_went_wrong_through_its_host(self):
        """The ISE has no console on which `[Console]::Error` could show a line, so an install
        that had failed looked like one that was done. The host of the ISE shows the line in its
        window, and that of a terminal writes it to the standard error where that is redirected."""
        code = self.code("install.ps1")
        self.assertNotIn("[Console]::Error", code)
        self.assertEqual(code.count('$Host.UI.WriteErrorLine("jobos: '), 1)

    def test_the_powershell_script_never_ends_the_powershell_it_is_pasted_into(self):
        """`exit` in text that `iex` evaluates closes the person's window. The script may
        end with a status only where it runs as a file of its own."""
        exits = [line.strip() for line in self.texts["install.ps1"].splitlines()
                 if re.search(r"(?i)(?<![\w-])exit(?![\w-])", line)
                 and not line.lstrip().startswith("#")]
        self.assertEqual(exits, ["if ($PSCommandPath) { exit 1 }"])


if __name__ == "__main__":
    unittest.main()
