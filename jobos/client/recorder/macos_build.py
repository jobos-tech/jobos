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

What a person allowed holds for what macOS goes by, and the signature says what that is. A build is
signed with the certificate that JobOS has made on this Mac (`macos_sign`): macOS then goes by the
certificate, whatever else changes from one build to the next. `JOBOS_SIGN_IDENTITY` names a
certificate of the person's own instead, or with `-` the ad hoc signature, which stands for one
exact build. A build is signed ad hoc as well where the Mac has no certificate and none can be made,
so that no build fails for want of one. Where the Mac has one that cannot be used at the moment, an
application that a certificate has signed is not replaced: macOS would ask the person about the ad
hoc build, and once more about the next one with the certificate.

Where macOS goes by something else than before, it refuses the new application the screen. It asks
nothing then, because it still has its entry for the one before: the switch in System Settings
stands at on, and switching it off and on again changes nothing. So where a build has replaced one
from which it differs in what macOS goes by, also where the kind of signature has changed, macOS is
told to forget that entry, and is then asked about the new one as `jobos client allow` has it asked.
The same is done where nothing differs for macOS and it does not let the application record the
screen, as after a question that nobody has answered.

macOS forgets the permission for the titles of Safari's windows as well then. A build does not ask
about that one again: it says what holds without it, and which command asks (`private_mac`).
"""

from __future__ import annotations

import argparse
import json
import os
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
from importlib import resources
from pathlib import Path
from typing import Callable

from jobos import paths
from jobos.client.recorder import macos_sign

SOURCES = ("main.swift", "Browsers.swift", "Calls.swift", "Events.swift", "Face.swift",
           "Front.swift", "Log.swift", "Menu.swift", "Titles.swift", "Info.plist",
           "JobOS.entitlements", "JobOS.icns", "build.sh")
"""The files that the application is built from. Its program begins in `main.swift`: where there
are several Swift files, only one of this name may have statements outside its functions."""

EARLIER_SOURCES = ("JobOS.swift",)
"""Names of sources that an earlier JobOS built from. A build that was ended can have left one."""

TOOLS = ("swiftc", "codesign")
"""The programs of Apple's command line tools that the build script starts."""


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


def _command(args: argparse.Namespace, ask: Callable[[dict], object] | None = None) -> int:
    try:
        return build(args.to, _system(), ask)
    except KeyboardInterrupt:
        # The directory that the build worked in is gone by now. `jobos setup` builds with
        # `build` itself, and has a sentence of its own for a Ctrl-C.
        print()
        print("jobos: the build was ended before it was done, and nothing of it is left. An "
              "application that was there is as it was.", file=sys.stderr)
        return 1


def source(name: str):
    """One of the application's source files, as this installation of the package holds it."""
    return resources.files(__package__) / "macos_app" / name


def place() -> Path:
    """Where the application is put when nobody names another directory."""
    from jobos.client.recorder import macos

    return macos.app_dirs()[0] / macos.BUNDLE


def identifier(app: Path) -> str:
    """The identifier that the application at `app` names in its own `Info.plist`, by which macOS
    knows it. Empty where there is none to read."""
    try:
        found = plistlib.loads((app / "Contents" / "Info.plist").read_bytes())
        return str(found["CFBundleIdentifier"])
    except Exception:
        # No application, one without the file, or a file that is no property list. The parser
        # has an error of its own for each way in which one can be broken.
        return ""


def _has_tools() -> bool:
    """Whether Apple's command line tools are installed on this Mac.

    A Mac without them has programs with the names of the tools all the same. Those open a
    dialog of Apple's that offers to install the tools, so starting one is no way to find out.
    Where `xcode-select` itself is not found, `build` looks for each of the tools by its name.
    """
    try:
        return subprocess.run(["xcode-select", "-p"], stdin=subprocess.DEVNULL,
                              stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL).returncode == 0
    except OSError:
        return True


def _recorder_runs() -> bool:
    """Whether a recorder runs for this computer, as `jobos client status` decides it."""
    from jobos.client import cli, describe, pairing

    dirs = paths.dirs()
    status = cli._read(pairing.recorder_dir(dirs) / "status.json")
    return describe.runs(status, time.time(), cli._held(dirs))


def certificate() -> tuple[macos_sign.Identity | None, str]:
    """The certificate of this Mac, with which a build is signed now. It is made where there is
    none. Where that is not possible the answer is None, and why. It is None as well where
    `JOBOS_SIGN_IDENTITY` says how the person wants a build signed: then nothing is made."""
    if os.environ.get("JOBOS_SIGN_IDENTITY"):
        return None, ""
    try:
        return macos_sign.identity(paths.dirs()), ""
    except macos_sign.Unusable as error:
        return None, str(error)


def asks_about_next(app: Path, own: macos_sign.Identity | None) -> bool:
    """Whether macOS can ask the person about a build that now takes the place of the application at
    `app`. `own` is what `certificate` has given for the build. macOS asks nothing where one
    certificate signs both: the one of this Mac, or one that the person names. Which certificate the
    person had named for the application at `app` is not known, so any is taken for the same one.
    Nor does it ask about an application that `_stays`."""
    if own:
        return not own.has_signed(app)
    if _stays(app):
        return False
    named = os.environ.get("JOBOS_SIGN_IDENTITY") or "-"
    return named == "-" or "certificate" not in macos_sign.requirement(app)


def _stays(app: Path) -> bool:
    """Whether the application at `app` is left as it is, where `certificate` has given none for the
    next one: the Mac has one that cannot be used at this moment, and a certificate has signed the
    application. That is taken for true where `codesign` does not say how it is signed."""
    return (not os.environ.get("JOBOS_SIGN_IDENTITY") and macos_sign.is_there(paths.dirs())
            and os.path.lexists(app) and "cdhash" not in macos_sign.requirement(app))


def build(to: str | None, system: str, ask: Callable[[dict], object] | None = None) -> int:
    """Build the application and put it into the Applications directory of the account, or
    into the directory `to`. Prints what a person is to know, and returns the status of the
    command: 0 when the application is in place, or when `system` is not macOS and needs
    none; 1 when it could not be built, or was not because a recorder runs or because its
    certificate cannot be used at this moment, with the reason on the standard error.

    Where macOS has to be asked about the application, `ask` is called with the settings that
    name it. Without one macOS is asked at once and the person's answer waited for. A caller
    that has a recorder to start first gives a function that keeps the settings, and asks later.
    """
    from jobos.client import cli
    from jobos.client.recorder import macos, supervisor

    if system != "darwin":
        print("Nothing to build: the helper application is needed on macOS only.")
        return 0
    if not _has_tools():
        print("jobos: the helper application is built with Apple's command line tools, and this "
              "Mac has none. Install them with `xcode-select --install`, then run this again. "
              "Apple's dialog for that may open behind this window.", file=sys.stderr)
        return 1
    for tool in TOOLS:
        if shutil.which(tool) is None:
            print("jobos: the helper application is built with Xcode's command line tools, "
                  f"and `{tool}` was not found: install them with `xcode-select --install`, "
                  "then run this again.", file=sys.stderr)
            return 1
    directory = Path(to).expanduser().absolute() if to else place().parent
    target = directory / macos.BUNDLE
    # Asked once the tools are there, so that nobody ends a recording for a build that
    # cannot be made yet.
    if os.path.lexists(target) and _recorder_runs():
        print("jobos: a recorder runs on this computer, and it would lose the screen if the "
              "application that it works through were replaced. End it first with `jobos "
              "client stop`. After the build, `jobos client autostart on` starts it again if "
              "it is the one that starts at login.", file=sys.stderr)
        return 1
    own, why = certificate()
    signing = {} if own is None else {
        "JOBOS_SIGN_IDENTITY": own.sha1, "JOBOS_SIGN_KEYCHAIN": str(own.keychain),
        "JOBOS_SIGN_HOME": str(own.home)}
    if own is None and _stays(target):
        print("jobos: the helper application was not built again, because the certificate with "
              f"which JobOS signs it cannot be used at this moment ({why}). Without it macOS would "
              f"ask again whether JobOS may record. The application at {target} is as it was. If "
              f"this stays so, delete the directory {paths.dirs().config / macos_sign.DIRECTORY}: "
              "the next build then makes another certificate, and macOS asks once more.",
              file=sys.stderr)
        return 1
    if why:
        print("jobos: the application gets a signature that stands for this one build, because "
              f"JobOS has no certificate for it on this Mac ({why}), so macOS asks again whether "
              "JobOS may record after every update that changes the application.",
              file=sys.stderr, flush=True)
    before = macos_sign.requirement(target) if os.path.lexists(target) else ""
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
                                  stderr=subprocess.STDOUT, text=True, errors="replace",
                                  env={**os.environ, **signing})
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
    if directory not in macos.app_dirs():
        print("The recorder does not look there by itself. Its settings have to name the "
              f"application as `app`, in {supervisor.settings_path()}:")
        print(f"    {json.dumps({'app': str(target / macos.PROGRAM)})}")
    same = bool(before) and macos_sign.requirement(target) == before
    if not replaced:
        print("`jobos client allow` has macOS ask whether it may use the screen and the "
              "microphone.")
    elif same and macos.allowed(str(target / macos.PROGRAM)).get("screen"):
        print(f"It is {_alike(target)} the one that was there, so what macOS allows it stays.")
    else:
        try:
            _ask_anew(target / macos.PROGRAM, ask or cli._allow_macos, same)
        except KeyboardInterrupt:
            # The application is in place, and only the question is left.
            return cli._left()
    return 0


def _alike(app: Path) -> str:
    """How the application at `app` is like the one before, where macOS goes by the same."""
    return ("the same as" if "cdhash" in macos_sign.requirement(app)
            else "signed with the same certificate as")


def _ask_anew(program: Path, ask: Callable[[dict], object], same: bool) -> None:
    """Have macOS forget what it kept for the build that `program` has taken the place of, and
    have `ask` ask about the new one. Where macOS does not forget it, the steps by hand are named
    and nothing is asked, because macOS would show no question. `same` says that macOS goes by the
    same for both, and does not let the application record the screen.

    The entry for the screen is in the way, and so is the one for the titles of browser windows
    where the new build differs for macOS. The one for the microphone holds for the build before
    alone, and macOS asks about the new one by itself. The application notes for itself that it has
    asked before, and from then on opens System Settings before it has macOS ask. That is of use
    only where macOS asks nothing any more, so the note goes too.
    """
    from jobos.client import private_mac
    from jobos.client.recorder import macos

    identifier = plistlib.loads(source("Info.plist").read_bytes())["CFBundleIdentifier"]
    # macOS knows the identifier of an application only once it has opened the application.
    macos.allowed(str(program))
    try:
        done = subprocess.run(["tccutil", "reset", "ScreenCapture", identifier],
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              errors="replace")
        failed = done.returncode != 0 and (done.stderr.strip() or f"status {done.returncode}")
        subprocess.run(["defaults", "delete", identifier, "asked"], stdin=subprocess.DEVNULL,
                       stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        if not same and not failed:
            for service in private_mac.permission().kept:
                subprocess.run(["tccutil", "reset", service, identifier],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                               stderr=subprocess.DEVNULL)
    except OSError as error:
        failed = str(error)
    if failed:
        what = ("macOS does not let this application record the screen, and did not forget what it "
                f"keeps of it ({failed}). Until it has, it gives the application no picture."
                if same else
                "this is a different build from the one that was there, and macOS did not forget "
                f"what it allowed that one ({failed}). Until it has, it gives the new one no "
                "picture.")
        print(f"jobos: {what} In System Settings, under Privacy & Security, Screen & System Audio "
              "Recording, select JobOS and press the minus sign under the list. Then `jobos "
              "client allow` has macOS ask again.", file=sys.stderr)
        return
    print(f"It is {_alike(macos.bundle(str(program)))} the one that was there, and macOS does not "
          "let it record the screen, so macOS was told to forget what it kept of it." if same else
          "It is a different build from the one that was there, so macOS was told to forget what "
          "it allowed that one.")
    if not same:
        for sentence in private_mac.after_another_build(paths.dirs()):
            print(sentence)
    ask({"app": str(program)})


def _put(built: Path, target: Path, aside: Path) -> bool:
    """Put the application `built` at `target`, and one that is there out of the way, at
    `aside`. Returns whether one was there.

    All three are in one directory tree, so each move is a rename. The place is empty only
    between the two renames. Where the second one fails, or a Ctrl-C comes between them, the
    first is undone.
    """
    replaced = os.path.lexists(target)
    try:
        if replaced:
            os.rename(target, aside)
        os.rename(built, target)
    except BaseException:
        if os.path.lexists(aside) and not os.path.lexists(target):
            os.rename(aside, target)
        raise
    return replaced
