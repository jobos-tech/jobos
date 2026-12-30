"""The monitors of a computer whose desktop tells no program of them, as KDE Plasma: which are on,
from the Linux kernel, and which of them a stream of the desktop shows, from PipeWire.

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
    try:
        done = subprocess.run(["pw-dump", str(node)], capture_output=True, encoding="utf-8",
                              errors="replace", stdin=subprocess.DEVNULL, timeout=ASK_SECONDS)
        # What has this as its serial number is printed too, and can stand in front of the stream.
        [name] = [one["info"]["props"]["media.name"] for one in json.loads(done.stdout)
                  if one["id"] == node]
        return name.removeprefix(STREAM) or None if name.startswith(STREAM) else None
    except (OSError, subprocess.SubprocessError, ValueError, LookupError, TypeError,
            AttributeError):
        return None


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
