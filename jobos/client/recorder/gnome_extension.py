"""The extension of GNOME that tells JobOS which windows are open (`gnome_shell`): how it stands
with it on this computer, how it is installed, and how it goes again.

GNOME's shell looks for the extensions of a person when it starts, which on Wayland is at the login,
and runs those that its setting `enabled-extensions` names. Its command `gnome-extensions` unpacks
an extension and refuses to switch on one that the running shell has not seen. So the setting is
written here, and a new extension counts from the next login on.
"""

from __future__ import annotations

import ast
import json
import os
import re
import shutil
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path

from jobos.client.recorder import front_gnome, linux

UUID = "tech.jobos.windows"
"""What GNOME calls the extension. Its directory has this name as well."""

SOURCE = Path(__file__).with_name("gnome_shell")
FILES = "metadata.json", "extension.js"

OLDEST = 45
"""The first GNOME whose extensions are modules, as this one is."""

SETTINGS = "org.gnome.shell"
SWITCHED_ON, SWITCHED_OFF = "enabled-extensions", "disabled-extensions"
"""The two lists in the shell's settings. An extension that is on both does not run."""

ALL_OFF = "disable-user-extensions"
"""The setting that switches every extension off. GNOME sets it by itself after a login at which the
shell has failed."""

COMMAND_SECONDS = 20
UP_SECONDS = 3
"""How long the running shell gets to start an extension that it knows."""

RECORDED = "your password manager is recorded like everything else"
PAUSE = "Pause the recording before you open it: `jobos client pause --for 5m`."

SENTENCES = {
    "missing": "GNOME tells no program which windows are open, so JobOS leaves nothing out here: "
               f"{RECORDED}. JobOS brings a small extension of the desktop that tells it to JobOS "
               "alone, and `jobos client leave-out extension on` installs it. Until then pause the "
               "recording before you open your password manager: `jobos client pause --for 5m`.",
    "waits": "The extension of the desktop that tells JobOS the open windows is installed. It "
             "counts from your next login on, and until then the recording is as before: "
             f"{RECORDED}. {PAUSE}",
    "off": "The extension of the desktop that tells JobOS the open windows is switched off, so "
           f"JobOS leaves nothing out here: {RECORDED}. `jobos client leave-out extension on` "
           "switches it on.",
    "all off": "GNOME's extensions are switched off, and with them the one that tells JobOS the "
               f"open windows. So JobOS leaves nothing out here: {RECORDED}. `gsettings set "
               f"{SETTINGS} {ALL_OFF} false` switches the extensions on.",
    "fails": "The extension of the desktop that tells JobOS the open windows gave no answer, so "
             f"JobOS leaves nothing out at this moment: {RECORDED}. {PAUSE} JobOS asks the "
             "extension every ten seconds, and your list counts again from its next answer on. For "
             "a newer GNOME `jobos update` can bring an extension that fits.",
}
"""What a person is told for each answer of `state` with which nothing is left out."""

CHANGED = ("JobOS's extension of the desktop has changed. Log out and in once, and the new one "
           "counts.")
"""What a person is told at the end of an update that has brought another one."""


def state() -> str:
    """How it stands with the extension on the desktop of this login:

    runs        it tells the windows
    missing     it is not installed
    waits       it is installed and switched on, and this login began before that
    off         it is installed and switched off
    all off     it is switched off with all the others
    fails       it is switched on and gives no answer, most likely because GNOME does not run it

    Empty where the desktop is no GNOME that could run it, and on X11, which tells its windows to
    every program."""
    return on_wayland() if linux.local_session()[1] == "wayland" else ""


def on_wayland() -> str:
    """The same for a caller who knows that this login is one on Wayland."""
    if front_gnome.version() < OLDEST:
        return ""
    if front_gnome.there():
        return "runs"
    if not place().is_dir():
        return "missing"
    if _setting(ALL_OFF) == "true":
        return "all off"
    if UUID not in _names(SWITCHED_ON) or UUID in _names(SWITCHED_OFF):
        return "off"
    return "fails" if _known() else "waits"


def sentences() -> list[str]:
    """What a person is told in a login on Wayland while the extension does not tell the windows.
    Nothing where the desktop is no GNOME that could run it."""
    return [SENTENCES[said]] if (said := on_wayland()) in SENTENCES else []


def records_all() -> bool:
    """Whether every screen that the person chooses in the desktop's dialog is recorded, now or from
    the next login on. Without the extension one is. For a caller who knows that this login is one
    on Wayland."""
    return on_wayland() in ("runs", "waits")


def place() -> Path:
    """The directory of the installed extension."""
    own = os.environ.get("XDG_DATA_HOME", "")
    shared = Path(own) if own.startswith("/") else Path.home() / ".local" / "share"
    return shared / "gnome-shell" / "extensions" / UUID


def install() -> str:
    """Install the extension for this account and switch it on. Returns how it stands then
    (`state`). Raises OSError with a sentence where GNOME does not take it."""
    known = _known()
    _unpack()
    for key, there in ((SWITCHED_ON, True), (SWITCHED_OFF, False)):
        _note(key, there)
    until = time.monotonic() + UP_SECONDS
    while (said := state()) == "fails" and known and time.monotonic() < until:
        time.sleep(0.1)
    return said


def refresh() -> bool:
    """Bring an extension that is installed up to the one of this JobOS, which counts from the next
    login on, and return whether it was another one. GNOME runs an extension only where that names
    the version of the shell, so after an update of GNOME the older one does not run. Nothing is
    done where none is installed, and nothing is said where it cannot be done: `state` tells
    whether the installed one runs."""
    try:
        if any((place() / name).read_bytes() != (SOURCE / name).read_bytes() for name in FILES):
            _unpack()
            return True
    except OSError:
        pass
    return False


def remove() -> None:
    """Take the extension and its entries in GNOME's settings away. Raises OSError with a sentence
    where they stay."""
    if _known():
        # The shell ends it with that. Without it, it would run until the logout.
        _do("gnome-extensions", "uninstall", UUID)
    if place().is_dir():
        shutil.rmtree(place())
    for key in (SWITCHED_ON, SWITCHED_OFF):
        _note(key, False)


def _unpack() -> None:
    with tempfile.TemporaryDirectory() as directory:
        packed = Path(directory, f"{UUID}.shell-extension.zip")
        with zipfile.ZipFile(packed, "w") as out:
            for name in FILES:
                out.writestr(name, (SOURCE / name).read_bytes())
        _do("gnome-extensions", "install", "--force", str(packed))


def _known() -> bool:
    """Whether the running shell has seen the extension."""
    return _run("gnome-extensions", "info", UUID).returncode == 0


# -- the shell's settings --------------------------------------------------------------------------

def _setting(key: str) -> str:
    return _run("gsettings", "get", SETTINGS, key).stdout.strip()


def _names(key: str) -> list[str]:
    """The extensions on one of the two lists. Raises OSError where it cannot be read, because it is
    written back with everything that was on it."""
    said = _do("gsettings", "get", SETTINGS, key)
    try:
        # An empty one is printed with its type, `@as []`.
        found = ast.literal_eval(re.sub(r"^@as\s*", "", said.strip()))
    except (ValueError, SyntaxError):
        found = None
    if not isinstance(found, list) or not all(isinstance(one, str) for one in found):
        raise OSError(f"GNOME's setting {key} cannot be read: {said.strip()}")
    return found


def _note(key: str, there: bool) -> None:
    """Have the extension on that list, or not on it, and leave the others as they are."""
    names = _names(key)
    if (UUID in names) != there:
        names = [*names, UUID] if there else [one for one in names if one != UUID]
        _do("gsettings", "set", SETTINGS, key, json.dumps(names, ensure_ascii=False))


# -- GNOME's commands ------------------------------------------------------------------------------

def _do(*command: str) -> str:
    """What the command prints. Raises OSError with what it says where it fails."""
    done = _run(*command)
    if done.returncode:
        said = " ".join(done.stderr.split()) or f"it ended with {done.returncode}"
        raise OSError(f"`{' '.join(command[:2])}` failed: {said}")
    return done.stdout


def _run(*command: str) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace",
                              stdin=subprocess.DEVNULL, timeout=COMMAND_SECONDS)
    except (OSError, subprocess.SubprocessError) as error:
        why = "it is not installed" if isinstance(error, FileNotFoundError) else str(error)
        return subprocess.CompletedProcess(command, 127, "", why)
