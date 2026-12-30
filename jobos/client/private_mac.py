"""The private windows of Safari, Chrome, Edge and Brave on a Mac, and the question for them.

These browsers tell a screen reader alone which of their windows are private, and macOS lets a
program hear that with a permission that reaches much further. So macOS asks for it only once the
person has read what it says of that permission and what JobOS does with it, and has said yes: in
the setup, or with `jobos client leave-out private on`. Enter is a no. Nothing else has it ask, and
until that yes nothing looks whether the permission is there (`leave_out.ask_browsers`).

Without the permission these windows are recorded like all others. The commands say that as a fact
and not as a fault.
"""

from __future__ import annotations

import platform
import re
import time
from typing import NamedTuple

from jobos import paths
from jobos.client import leave_out
from jobos.client.recorder import front

COMMAND = "`jobos client leave-out private on`"

NOT_NOW, YES = "Not now.", "Yes, macOS asks next."


class Permission(NamedTuple):
    """The permission as one release of macOS has it, in its own words."""

    name: str
    """What the list in System Settings is called, under Privacy & Security."""
    says: str
    """What stands above that list."""
    asks: str
    """What the window of its question says that JobOS would like to do."""


ACCESSIBILITY = Permission(
    "Accessibility", "Allow the applications below to control your computer.",
    "control this computer using accessibility features")
"""As macOS 26 and those before it have it."""

DEVICE_CONTROL = Permission(
    "Device Control and Data Access",
    "Apps with this access can view and send email, edit contacts and photos, monitor your "
    "keyboard, track websites, record your screen, control any app on your Mac, and more.",
    "control this Mac and access your data")
"""As macOS 27 has it."""


def permission() -> Permission:
    """The one of this Mac."""
    release = re.match(r"\d+", platform.mac_ver()[0])
    return ACCESSIBILITY if release and int(release[0]) < 27 else DEVICE_CONTROL


# -- what is so ------------------------------------------------------------------------------------

def lacking(dirs: paths.Dirs) -> list[str]:
    """The browsers whose private windows this Mac records because macOS does not let JobOS hear
    which they are. None where nothing would change that: on another system, where the person has
    private windows recorded, and with a helper application that does not know it.

    Raises `ValueError` where the recorder's settings or the person's list cannot be read."""
    if leave_out.how(dirs) != "cut":
        return []
    return leave_out.unheard(leave_out.hears(dirs, time.time()))


def recorded(names: list[str]) -> str:
    """That those of these browsers are recorded, and what would change it."""
    return (f"Private windows of {front.named(names)} are recorded like any other window. To know "
            "them, JobOS would have to read the titles of these browsers' windows, which takes "
            f"the permission that macOS calls \"{permission().name}\". {COMMAND} shows what macOS "
            "says of it, and asks you.")


def how_it_is(hears: list[str] | None) -> list[str]:
    """What `jobos client leave-out` says of these browsers: whose private windows are recorded, and
    what JobOS does with the permission where it has it. `hears` is what `leave_out.hears`
    answers. Nothing where that is no question."""
    if hears is None:
        return []
    lacks = leave_out.unheard(hears)
    names = [one for one in leave_out.ASKED if one not in lacks]
    has = (f"JobOS has the permission of macOS that is called \"{permission().name}\". It reads "
           f"the titles of the windows of {front.named(names)} with it, and does nothing else."
           ) if names else ""
    return [*filter(None, [has, recorded(lacks) if lacks else ""])]


def after_another_build(dirs: paths.Dirs) -> list[str]:
    """What is said where a build of the application has taken the place of one from which it
    differs for macOS, which has forgotten then what it allowed that one. Nothing where the person
    had not said yes to this, or their list cannot be read."""
    try:
        found = leave_out.current(dirs)
    except leave_out.Unreadable:
        return []
    if not (found.private and found.ask_browsers):
        return []
    return [f"That includes the titles of browser windows: private windows of "
            f"{front.named(list(leave_out.ASKED))} are recorded like any other window from now on. "
            f"{COMMAND} asks about it again."]


def in_the_status(hears: list[str] | None) -> list[str]:
    """The same in the one row of `jobos client status`."""
    if hears is None:
        return []
    said = f"Private windows of {front.named(leave_out.browsers('cut', hears))} are left out."
    lacks = leave_out.unheard(hears)
    return [said + (f" Those of {front.named(lacks)} are recorded like any other window: `jobos "
                    "client leave-out` says why." if lacks else "")]


# -- the question ----------------------------------------------------------------------------------

def at_the_setup(dirs: paths.Dirs, terminal, asks: bool) -> None:
    """Ask the person where something is lacking. Without `asks` the command is named that does."""
    try:
        names = lacking(dirs)
    except ValueError:          # the setup has said what is wrong with the settings
        return
    if names and asks:
        ask(dirs, terminal, names)
    elif names:
        terminal.say(recorded(names))


def at_the_command(dirs: paths.Dirs, names: list[str]) -> list[str]:
    """The same for `jobos client leave-out private on`. A Ctrl-C is a no. Nobody is asked without a
    terminal, and the answer is what is said then: where the command asks."""
    from jobos.setup import Terminal        # which uses the module of the list itself

    if not names:
        return []
    terminal = Terminal()
    if not terminal.interactive():
        return [f"For {front.named(names)}, run this command in a terminal of the Mac: it shows "
                f"what macOS says of the permission \"{permission().name}\", which this takes, and "
                "asks you."]
    try:
        ask(dirs, terminal, names)
    except (KeyboardInterrupt, EOFError):
        print()     # below the question
        terminal.say(f"{COMMAND} asks this again.")
    return []


def ask(dirs: paths.Dirs, terminal, names: list[str]) -> None:
    """Say what the permission is and what JobOS does with it, ask the person, and have macOS ask
    where they say yes. What came of it is said. `terminal` is the one of the setup."""
    this, them = permission(), front.named(names)
    terminal.say()
    terminal.say(f"{them} tell only a screen reader which of their windows are private. macOS lets "
                 f"a program hear that with a permission that it calls \"{this.name}\". It says of "
                 f"it: \"{this.says}\"")
    terminal.say("JobOS would do one thing with it: read the titles of the windows of these "
                 f"browsers. Without it, private windows of {them} are recorded like any other "
                 "window.")
    if terminal.choose("Let JobOS read these titles, so that it leaves their private windows out?",
                       [NOT_NOW, YES]) == 0:
        terminal.say(f"{COMMAND} asks this again.")
        return
    leave_out.ask_browsers(dirs)
    if _macos_asks(terminal):
        terminal.say(f"macOS shows a window now that says that JobOS would like to {this.asks}. "
                     "Choose Open System Settings there, turn JobOS on in the list and give the "
                     "password of the account. Where no window comes, the list is in System "
                     f"Settings, under Privacy & Security, {this.name}.")
        terminal.line("Press Enter once JobOS is turned on there, or to go on without it:")
    if _lets(dirs):
        terminal.say(f"Private windows of {them} are left out from now on.")
    else:
        terminal.say(f"macOS does not let JobOS read these titles yet. Private windows of {them} "
                     "are recorded like any other window, and are left out once JobOS is turned "
                     "on in that list. `jobos client leave-out` says how it is.")


def _macos_asks(terminal) -> bool:
    """Have macOS ask. False where it did not open the application, which is said."""
    from jobos.client.recorder import macos, supervisor

    app = macos.app_program(supervisor.load_config(supervisor.settings_path()))
    try:
        macos.ask_for_titles(app)
    except OSError as error:
        terminal.say(f"macOS did not open the helper application at {macos.bundle(app)}: {error}")
        return False
    return True


def _lets(dirs: paths.Dirs, tries: int = 4) -> bool:
    """Whether nothing is lacking any more. A recorder that runs notices it within a second or two,
    and it alone can say that it does."""
    for left in reversed(range(tries)):
        if not lacking(dirs):
            return True
        if left:
            time.sleep(1)
    return False
