"""The rule of KDE Plasma that hides notifications while a program shares the screen.

Plasma has it on from the start: the desktop's portal switches "Do Not Disturb" on when a share
opens, and off when it ends. JobOS shares the screen for as long as it records, so nothing would be
shown of a person's mail, chats and calendar. A program cannot tell the portal that nobody looks at
its share. What can be changed is the rule, which stands in Plasma's settings for notifications. The
portal reads it when a share opens.
"""

from __future__ import annotations

import subprocess
import sys

from jobos import files, paths
from jobos.client.recorder import linux

FILE = "plasma-rule.json"
"""The file in the state directory that is there while the rule is off by JobOS's doing."""

KEY = "--file", "plasmanotifyrc", "--group", "DoNotDisturb", "--key", "WhenScreenSharing"
COMMAND = f"`kwriteconfig6 {' '.join(KEY)} false`"
COMMAND_SECONDS = 20

HIDDEN = ("KDE Plasma switches \"Do Not Disturb\" on while a program shares the screen, and JobOS "
          "shares it for as long as it records. So the desktop shows you no notifications, as of "
          "your mail, your chats and your calendar.")
IN_A_CALL = "notifications are also seen in a call in which you show your screen"
ANEW = ("It counts from the next share on: after `jobos client pause` and `jobos client resume`, "
        "or from your next login.")
IN_THE_STATUS = ("While JobOS records, KDE Plasma shows you no notifications, because it switches "
                 f"\"Do Not Disturb\" on for every shared screen. {COMMAND} ends that. {ANEW}")


def hides() -> bool:
    """Whether the rule is on and concerns the recording. On X11 JobOS records without a share, and
    of another desktop or one whose settings cannot be read nothing is said."""
    return (sys.platform.startswith("linux") and "kde" in linux.desktops()
            and linux.local_session()[1] == "wayland" and _reads() is True)


def in_the_status(status: dict | None) -> list[str]:
    """What `jobos client status` says of it, for a recorder with this `status`: nothing where it
    has no share open."""
    capture = status.get("capture") if isinstance(status, dict) else None
    shares = isinstance(capture, dict) and capture.get("portal") == "open"
    return [IN_THE_STATUS] if shares and hides() else []


def switch_off(dirs: paths.Dirs) -> None:
    """Switch the rule off, and note that JobOS did. Raises OSError with a sentence where Plasma's
    settings do not take it."""
    files.write_json(dirs.state / FILE, {"switched_off": True}, private=True)
    try:
        _do("kwriteconfig6", *KEY, "false")
    except OSError:
        files.remove(dirs.state / FILE)
        raise


def switched_off(dirs: paths.Dirs) -> bool:
    """Whether the rule is off because JobOS has switched it off. Where the person has switched it
    on since, there is nothing to put back."""
    return (dirs.state / FILE).is_file() and _reads() is False


def put_back(dirs: paths.Dirs) -> None:
    """Have the rule as it was: on, which it is without an entry of its own. Raises OSError with a
    sentence where Plasma's settings do not take it."""
    _do("kwriteconfig6", *KEY, "--delete", "")
    files.remove(dirs.state / FILE)


def _reads() -> bool | None:
    """Whether the rule is on, by Plasma's settings. None where they cannot be read."""
    try:
        said = _do("kreadconfig6", *KEY, "--default", "true").strip().lower()
    except OSError:
        return None
    return said not in ("false", "no", "off", "0")      # as KDE reads such a value


def _do(*command: str) -> str:
    """What the command prints. Raises OSError with what it says where it fails."""
    try:
        done = subprocess.run(command, capture_output=True, encoding="utf-8", errors="replace",
                              stdin=subprocess.DEVNULL, timeout=COMMAND_SECONDS)
    except FileNotFoundError:
        raise OSError(f"`{command[0]}` is not installed") from None
    except subprocess.SubprocessError as error:
        raise OSError(str(error)) from error
    if done.returncode:
        said = " ".join(done.stderr.split()) or f"it ended with {done.returncode}"
        raise OSError(f"`{command[0]}` failed: {said}")
    return done.stdout
