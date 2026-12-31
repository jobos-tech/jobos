"""Whether the list of what is left out counts on a GNOME desktop with Wayland, and since when it
counts no longer.

There it counts while GNOME runs JobOS's extension (`gnome_extension`), and GNOME can end that by
itself. It switches every extension off after a login at which its shell has failed, and after an
update it runs none that does not name the new version. The recording goes on without the list then,
because a recorder that stops by itself would be the worse surprise. But the person has relied on
the list until that moment. So they are told once that it ended, and once when it counts again.

Where the list has never counted there is nothing to tell: `jobos setup` has said that the extension
waits for the next login. A login or a new start of the recorder can lie between the two states, so
the recorder keeps what it knows in `FILE`, and the icon keeps beside it which end it has told
(`TOLD`). Both are in the directory `front`. The recorder's report has the first as `list`, and the
icon, `jobos client status` and the page of the server go by that.
"""

from __future__ import annotations

import contextlib
import time
from pathlib import Path

from jobos import files

FILE, TOLD = "counted.json", "counted-told.json"

ENDS = {
    "off": "GNOME has switched JobOS's extension off",
    "all off": "GNOME has switched all extensions off, and JobOS's with them",
    "missing": "JobOS's extension is gone from GNOME",
    "fails": "JobOS's extension for GNOME gives no answer",
}
"""How the list has come to count no longer, by the answer of `gnome_extension.on_wayland`, as the
beginning of a sentence."""

WAYS_BACK = {
    "off": "`jobos client leave-out extension on` switches it on.",
    "all off": "`gsettings set org.gnome.shell disable-user-extensions false` switches them on.",
    "missing": "`jobos client leave-out extension on` installs it.",
    "fails": "JobOS goes on asking it. For a newer GNOME `jobos update` can bring one that fits.",
}

ENDED = "JobOS leaves nothing out anymore"
"""The title of the notification that the list counts no longer."""

AGAIN = ("JobOS leaves out again what is on your list",
         "GNOME runs JobOS's extension again. While a password manager or something else on your "
         "list can be seen, no picture is recorded.")
"""The title and the text of the notification that the list counts again."""


def look(directory: Path, tells: bool) -> dict | None:
    """What is known of the list once GNOME was asked whether it runs the extension, with the answer
    `tells`: whether it `counts`, and where it does no longer, `since` when, in whole seconds since
    1970, and `why` (`ENDS`). None where it has never counted, where the extension waits for the
    next login, and on a desktop that is no GNOME.

    GNOME is asked for the reason once, when the list has just ended to count."""
    kept = _read(directory / FILE)
    if tells:
        found = {"counts": True}
    elif not kept.get("counts"):
        return kept if ended(kept) else None
    else:
        found = {"counts": False, "since": int(time.time()), "why": _why()}
        if not ended(found):
            return None
    if found != kept:
        _write(directory / FILE, found)
    return found


def forget(directory: Path) -> None:
    """The person has switched the extension off or on with JobOS's own command, which has said what
    that means. So the list has not counted until GNOME runs the extension the next time."""
    with contextlib.suppress(OSError):
        (directory / FILE).unlink()


def ended(said: object) -> str | None:
    """How the list has come to count no longer (`ENDS`), by what `look` has said. None where it
    counts, or where nothing is known of it."""
    if not isinstance(said, dict) or said.get("counts") or not isinstance(said.get("since"), int):
        return None
    return ENDS.get(said.get("why"))


def notice(directory: Path, said: object) -> tuple[str, str] | None:
    """The title and the text of the notification that is due, by what the recorder's report has of
    the list. None where none is, because nothing has changed since the last one. That it counts
    again is said to whoever was told that it had ended."""
    told = _read(directory / TOLD).get("since")
    if how := ended(said):
        if said["since"] == told:
            return None
        _write(directory / TOLD, {"since": said["since"]})
        return ENDED, (f"{how}, so password managers and what you left out are recorded again. "
                       f"{WAYS_BACK[said['why']]}")
    if told is None or not isinstance(said, dict) or not said.get("counts"):
        return None
    _write(directory / TOLD, {})
    return AGAIN


def _why() -> str:
    from jobos.client.recorder import gnome_extension

    try:
        return gnome_extension.on_wayland()
    except OSError:         # GNOME's settings cannot be read
        return "fails"


def _read(path: Path) -> dict:
    try:
        found = files.read_json(path)
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


def _write(path: Path, value: dict) -> None:
    with contextlib.suppress(OSError):      # a full disk: it is known until the program ends
        files.write_json(path, value)
