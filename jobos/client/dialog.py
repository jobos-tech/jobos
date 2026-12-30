"""What a person is told of the dialog in which a Linux desktop on Wayland asks which screen JobOS
may see: how to know it, and what to choose there.

Each desktop has a dialog of its own, and none of them names JobOS. GNOME's and KDE Plasma's were
looked at, and their own words stand here. Of another desktop nothing is said that it may not have.
"""

from __future__ import annotations

import contextlib
from pathlib import Path

from jobos.client.recorder import linux

CONNECTORS = Path("/sys/class/drm")
"""Where the kernel says what is connected to this computer's graphics."""


def before_it() -> str:
    """What the setup says before it has the dialog opened, which covers the terminal."""
    names = linux.desktops()
    if "kde" in names:
        return ("KDE's is called \"Screen Sharing\", and the application of which it speaks is "
                f"JobOS: {_on_kde()}")
    if "gnome" in names:
        return ("GNOME's says \"An app wants to share your screen\", and that app is JobOS: choose "
                "the whole screen there, if it is not chosen yet, and click Share.")
    return "It may not name JobOS. Choose the whole screen there and allow it."


def for_allow(explained: bool) -> str:
    """The same for `jobos client allow`. A desktop that still has the answer from before may ask
    nothing. With `explained` the person has read `before_it` a moment ago."""
    choose = "choose the whole screen and allow it."
    if "kde" in linux.desktops():
        choose = "click on your monitor." if explained else _on_kde()
    return f"If the desktop asks which screen to share, {choose}"


def _on_kde() -> str:
    several = (", or on \"Full Workspace\", which is all of your screens in one picture"
               if _monitors() > 1 else "")
    return (f"click on your monitor, which stands there under the name of its maker{several}. That "
            "click is the answer. Leave \"Allow restoring on future sessions\" ticked. \"New "
            "Virtual Output\" and \"Rectangular Region\" are not your screen.")


def _monitors() -> int:
    """How many monitors are connected and on. None where the kernel says nothing of them."""
    on = 0
    for said in CONNECTORS.glob("card*-*/enabled"):
        with contextlib.suppress(OSError):
            on += said.read_text().strip() == "enabled"
    return on
