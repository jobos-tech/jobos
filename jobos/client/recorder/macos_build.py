"""`jobos client helper build`: build the helper application on the Mac it is to run on.

macOS gives the permissions for the screen and the microphone to an application. The one
that holds them for the recorder, JobOS.app, is compiled on the Mac that is to be recorded:
its sources travel with this package, in the directory `macos_app` beside this module, and
the command builds them with Xcode's command line tools. Nothing here asks for elevated
rights.

The recipe is the shell script among the sources, `build.sh`. This module runs it on a copy
of the sources, in a temporary directory beside the place of the application, and puts the
result in place only once the script has ended well. So a build that fails or is interrupted
leaves an application that is there as it was.

No application is replaced while a recorder runs. The recorder works through the application, and
once another one is in its place, also one that is the same to the byte, macOS gives the running
one no picture any more. Where no application is, a build takes nothing from a recorder: it starts
without the application too, and records once it is there.
"""

from __future__ import annotations

import argparse
import json
import os
import shutil
import subprocess
import sys
import tempfile
import time
from importlib import resources
from pathlib import Path

SOURCES = ("JobOS.swift", "Info.plist", "JobOS.entitlements", "build.sh")
"""The files that the application is built from."""

TOOLS = ("swiftc", "codesign")
"""The programs of Xcode's command line tools that the build script starts."""


def add_parser(actions: argparse._SubParsersAction) -> None:
    """Register `jobos client helper build` among the actions of the client."""
    helper = actions.add_parser(
        "helper", help="the helper application that the recorder works through on macOS")
    verbs = helper.add_subparsers(dest="verb", metavar="VERB", required=True)
    build_it = verbs.add_parser(
        "build", help="build the helper application on this Mac",
        description="Builds JobOS.app, the application that holds the permissions for the "
                    "screen and the microphone on macOS, with Xcode's command line tools, "
                    "and puts it into the Applications directory of your account.")
    build_it.add_argument("--to", metavar="DIR",
                          help="write DIR/JobOS.app instead, and say what the recorder's "
                               "settings then have to name")
    build_it.set_defaults(run=_command)


def _system() -> str:
    return sys.platform


def _command(args: argparse.Namespace) -> int:
    return build(args.to, _system())


def source(name: str):
    """One of the application's source files, as this installation of the package holds it."""
    return resources.files(__package__) / "macos_app" / name


def _recorder_runs() -> bool:
    """Whether a recorder runs for this computer, as `jobos client status` decides it."""
    from jobos import paths
    from jobos.client import cli, describe, pairing

    dirs = paths.dirs()
    status = cli._read(pairing.ring_dir(dirs) / "status.json")
    return describe.runs(status, time.time(), cli._held(dirs))


def build(to: str | None, system: str) -> int:
    """Build the application and put it into the Applications directory of the account, or
    into the directory `to`. Prints what a person is to know, and returns the status of the
    command: 0 when the application is in place, or when `system` is not macOS and needs
    none; 1 when it could not be built, or was not because a recorder runs, with the reason
    on the standard error.
    """
    from jobos.client.recorder import macos, supervisor

    if system != "darwin":
        print("Nothing to build: the helper application is needed on macOS only.")
        return 0
    for tool in TOOLS:
        if shutil.which(tool) is None:
            print("jobos: the helper application is built with Xcode's command line tools, "
                  f"and `{tool}` was not found: install them with `xcode-select --install`, "
                  "then run this again.", file=sys.stderr)
            return 1
    directory = Path(to).expanduser().absolute() if to else macos.app_dirs()[0]
    target = directory / macos.BUNDLE
    # Asked once the tools are there, so that nobody ends a recording for a build that
    # cannot be made yet.
    if os.path.lexists(target) and _recorder_runs():
        print("jobos: a recorder runs on this computer, and it would lose the screen if the "
              "application that it works through were replaced. End it first with `jobos "
              "client stop`. After the build, `jobos client autostart on` starts it again if "
              "it is the one that starts at login.", file=sys.stderr)
        return 1
    print("Building the JobOS helper application. This takes about a minute.", flush=True)
    try:
        directory.mkdir(parents=True, exist_ok=True)
        # Beside the target, so that the result is put in place by renaming it, which
        # copies nothing and cannot end halfway.
        with tempfile.TemporaryDirectory(dir=directory, prefix=".jobos-build-") as work:
            for name in SOURCES:
                Path(work, name).write_bytes(source(name).read_bytes())
            done = subprocess.run(["sh", str(Path(work, "build.sh")), str(Path(work, "out"))],
                                  cwd=work, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                                  stderr=subprocess.STDOUT, text=True, errors="replace")
            if done.returncode != 0:
                # What the script and the tools it started said: it names the fault.
                print(done.stdout.rstrip("\n"), file=sys.stderr)
                kept = f" The one at {target} is as it was." if os.path.lexists(target) else ""
                print("jobos: the helper application was not built: its build script ended "
                      f"with status {done.returncode}.{kept}", file=sys.stderr)
                return 1
            replaced = _put(Path(work, "out", macos.BUNDLE), target, Path(work, "replaced"))
    except OSError as error:
        print(f"jobos: the helper application could not be built at {target}: {error}",
              file=sys.stderr)
        return 1
    print(f"The helper application is at {target}.")
    if replaced and os.environ.get("JOBOS_SIGN_IDENTITY", "") in ("", "-"):
        print("It replaces the one that was there, so macOS may ask for the screen and the "
              "microphone again: an ad hoc signature stands for one exact build.")
    if directory not in macos.app_dirs():
        print("The recorder does not look there by itself. Its settings have to name the "
              f"application as `app`, in {supervisor.settings_path()}:")
        print(f"    {json.dumps({'app': str(target / macos.PROGRAM)})}")
    print("macOS asks for the screen and the microphone in its name when the recorder first "
          "starts:\n`jobos client allow` asks now.")
    return 0


def _put(built: Path, target: Path, aside: Path) -> bool:
    """Put the application `built` at `target`, and one that is there out of the way, at
    `aside`. Returns whether one was there.

    All three are in one directory tree, so each move is a rename. The place is empty only
    between the two renames, and where the second one fails the first is undone.
    """
    replaced = os.path.lexists(target)
    if replaced:
        os.rename(target, aside)
    try:
        os.rename(built, target)
    except OSError:
        if replaced:
            os.rename(aside, target)
        raise
    return replaced
