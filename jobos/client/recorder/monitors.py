"""The monitors of a computer whose desktop tells no program of them, as KDE Plasma: which are on,
from the Linux kernel, and which of them a stream of the desktop shows, from PipeWire. That also
gives a stream of any desktop a number that no other thing ever gets (`serial`).

The kernel has a directory for each connector, and KWin calls the monitor there by the name of the
connector as well.
"""

from __future__ import annotations

import contextlib
import json
import subprocess
from pathlib import Path
from typing import NamedTuple

CONNECTORS = Path("/sys/class/drm")

STREAM = "kwin-screencast-"
"""How KWin begins the name of a stream. Behind it stands the name of a connector, or where a part
of the desktop begins and its size. All screens together are such a part."""

OF_A_SCREEN = "Stream/Output/Video"
"""What PipeWire calls the kind of a stream that a desktop makes of a screen. A camera is a
`Video/Source`."""

ASK_SECONDS = 2
"""How long PipeWire has for its answer. The permission that came with the stream is not saved yet
then, and the supervisor kills a holder that has not ended after three (`linux.Capture.close`)."""


class Monitor(NamedTuple):
    """A monitor that is connected."""

    connector: str
    name: str
    """The connector with what the maker has given the monitor: numbers for the maker, the product
    and the single one, and the date. Another one can be at the same connector in another place."""
    enabled: bool
    awake: bool


def on() -> dict[str, str]:
    """The names of the monitors that are on, by their connectors. Empty while all of them are dark,
    and where the kernel tells of none."""
    there = _connected()
    # A driver can leave out which of them the desktop uses. Then every one is taken for one.
    used = [one for one in there if one.enabled] or there
    return {one.connector: one.name for one in used if one.awake}


def dark() -> bool:
    """Whether monitors are connected and none of them is on."""
    return bool(_connected()) and not on()


def shown(node: int) -> str | None:
    """What the stream with this number in PipeWire shows: the name of a connector, or another text
    for a part of the desktop. None where that is not told."""
    [name] = _told(node, "media.name")
    if not isinstance(name, str) or not name.startswith(STREAM):
        return None
    return name.removeprefix(STREAM) or None


def serial(node: int) -> int | None:
    """The serial number of the stream of a screen that has this number in PipeWire now. The number
    is given out anew within seconds of the stream's end, and the serial one never. None where
    nothing tells it, and for anything but the stream of a screen."""
    number, kind = _told(node, "object.serial", "media.class")
    return number if isinstance(number, int) and kind == OF_A_SCREEN else None


def _told(node: int, *names: str) -> list:
    """These properties of what has this number in PipeWire, each None where it is not told."""
    try:
        done = subprocess.run(["pw-dump", str(node)], capture_output=True, encoding="utf-8",
                              errors="replace", stdin=subprocess.DEVNULL, timeout=ASK_SECONDS)
        # What has this as its serial number is printed too, and can stand in front of it.
        [said] = [one["info"]["props"] for one in json.loads(done.stdout) if one["id"] == node]
        return [said.get(name) for name in names]
    except (OSError, subprocess.SubprocessError, ValueError, LookupError, TypeError,
            AttributeError):
        return [None] * len(names)


def _connected() -> list[Monitor]:
    found = []
    for place in sorted(CONNECTORS.glob("card*-*")):
        with contextlib.suppress(OSError):      # it can go while it is read
            status, enabled, dpms = ((place / file).read_text().strip()
                                     for file in ("status", "enabled", "dpms"))
            if status == "connected":
                connector = place.name.partition("-")[2]
                made = (place / "edid").read_bytes()[8:18].hex()
                found.append(Monitor(connector, f"{connector} {made}".strip(),
                                     enabled == "enabled", dpms == "On"))
    return found
