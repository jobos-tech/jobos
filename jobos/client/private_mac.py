"""The private windows of Safari, Chrome, Edge and Brave on a Mac, and the questions for them.

Chrome, Edge and Brave tell a program which of their windows are private if macOS lets it ask. For
that macOS has the person click once for each browser, in a window that has JobOS's own sentence of
what it asks. So Enter is a yes to the question that comes before: in the setup, and with `jobos
client leave-out private on`. Nothing has macOS ask before that yes. After it the recorder does so
too, for a browser that did not run then.

Safari says it to a screen reader alone, and macOS lets a program hear that with a permission that
reaches much further. So the setup says only that its private windows are recorded, and the command
asks. The person reads first what macOS says of that permission and what JobOS does with it, and
Enter is a no. Until their yes nothing looks whether it is there (`leave_out.ask_safari`).

Where JobOS may not ask, these windows are recorded like all others. The commands say that as a fact
and not as a fault. What holds for each browser is what macOS has answered for that one.
"""

from __future__ import annotations

import platform
import re
import time
from collections.abc import Mapping
from typing import NamedTuple

from jobos import paths
from jobos.client import leave_out
from jobos.client.leave_out import ALLOWED, BY_EVENT, OPEN, REFUSED, SAFARI, UNASKED
from jobos.client.recorder import front

COMMAND = "`jobos client leave-out private on`"

LEAVE_OUT, RECORD = "Yes, leave them out.", "No, record them like any other window."
"""The answers for the browsers that JobOS asks by an Apple Event."""

NOT_NOW = "Not now."

SWITCHES = "System Settings, under Privacy & Security, Automation, JobOS"
"""Where the person finds a switch for each of the browsers that JobOS asks by an Apple Event."""

PAGE = "x-apple.systempreferences:com.apple.preference.security?Privacy_Accessibility"
"""What opens the page of the permission for Safari."""


class Permission(NamedTuple):
    """The permission for Safari as one release of macOS has it, in its own words."""

    name: str
    """What the list in System Settings is called, under Privacy & Security."""
    says: str
    """What stands above that list."""
    yes: str
    """The answer of a person who wants to give it."""
    then: str
    """What macOS does once JobOS has had it ask, and what the person has to do."""
    done: str
    """What the person sees there once it is done."""
    kept: tuple[str, ...] = ("Accessibility",)
    """The words by which `tccutil` takes it back."""


def _with_a_window(name: str, says: str, asks: str) -> Permission:
    """One that macOS asks for in a window, which says what JobOS would like to do."""
    return Permission(
        name, says, "Yes, macOS asks next.",
        f"macOS shows a window now that says that JobOS would like to {asks}. Choose Open System "
        "Settings there, turn JobOS on in the list and give the password of the account. Where no "
        f"window comes, the list is in System Settings, under Privacy & Security, {name}.",
        "JobOS is turned on there")


ACCESSIBILITY = _with_a_window(
    "Accessibility", "Allow the applications below to control your computer.",
    "control this computer using accessibility features")
"""As macOS 26 and those before it have it."""

DEVICE_CONTROL = _with_a_window(
    "Device Control and Data Access",
    "Apps with this access can view and send email, edit contacts and photos, monitor your "
    "keyboard, track websites, record your screen, control any app on your Mac, and more.",
    "control this Mac and access your data")
"""As macOS 27.0 to 27.2 have it."""

OVERRIDE = Permission(
    "System & App Protection Override",
    "Apps that override system and app protections can fully control your Mac and apps, which "
    "allows them to gain access to all of your data.",
    "Yes, for Safari alone.",
    "System Settings shows that page now. Press the plus sign there and choose JobOS under "
    "Recently Requested. Then choose \"Choose Apps\" and not the button on the left, which would "
    "give JobOS the whole Mac. Press the plus sign again, choose Safari, press Add and give the "
    "password of the account. At last choose Always in the menu beside Safari, give the password "
    "once more and press Done. With Ask First, which stands there before, macOS lets JobOS hear "
    "Safari only until the next day.",
    "Safari stands there with Always",
    ("Accessibility", "AccessibilityPerTarget"))
"""As macOS 27.3 has it. It shows no window of its own. The person can give the permission for
single applications there, and macOS keeps that apart: the first of the two words leaves it in
force. An older `tccutil` ends with an error for the second."""


def permission() -> Permission:
    """The one of this Mac."""
    release = [int(part) for part in re.findall(r"\d+", platform.mac_ver()[0])]
    return OVERRIDE if not release or release >= [27, 3] \
        else DEVICE_CONTROL if release >= [27] else ACCESSIBILITY


# -- what is so ------------------------------------------------------------------------------------

def unasked(dirs: paths.Dirs) -> list[str]:
    """The installed browsers whose private windows this Mac records and about which the person has
    not said yes. None where no yes would change that: on another system, where the person has
    private windows recorded, and with a helper application that does not know it.

    Raises `ValueError` where the recorder's settings or the person's list cannot be read."""
    told = _told(dirs)
    return [name for name in leave_out.recorded(told) if told[name] == UNASKED]


def _told(dirs: paths.Dirs) -> dict[str, str] | None:
    return leave_out.told(dirs, time.time()) if leave_out.how(dirs) == "cut" else None


def recorded(names: list[str]) -> str:
    """That those of these browsers are recorded, and what would change it."""
    return (f"Private windows of {front.named(names)} are recorded like any other window, until "
            f"you let JobOS ask which windows are private: {COMMAND}.")


def refused(names: list[str]) -> str:
    """The same where the person has said yes to JobOS and macOS does not let it ask."""
    return (f"macOS does not let JobOS ask {front.named(names)} which windows are private, so they "
            f"are recorded like any other window. The switch for that is in {SWITCHES}.")


def refused_by_safari() -> str:
    """The same of Safari, which has no such switch."""
    return ("macOS does not let JobOS read the titles of Safari's windows, so its private windows "
            f"are recorded like any other window. {COMMAND} says what to do.")


def waits(names: list[str]) -> str:
    """What is so while macOS has not asked the person about these browsers yet."""
    return (f"macOS asks you once about {front.named(names)}, the first time that "
            f"{'each of them' if len(names) > 1 else 'it'} runs while JobOS records. Until you "
            "have answered, JobOS records none of its windows.")


def _where(told: Mapping[str, str], state: str) -> list[str]:
    """Those of the browsers that JobOS asks by an Apple Event for which this holds."""
    return [name for name in BY_EVENT if told.get(name) == state]


def how_it_is(told: Mapping[str, str] | None) -> list[str]:
    """What `jobos client leave-out` says of these browsers: what JobOS does with what macOS allows
    it, and whose private windows are recorded. `told` is what `leave_out.told` answers. Nothing
    where that is no question."""
    if told is None:
        return []
    said, asks, not_yet = [], _where(told, ALLOWED), _where(told, OPEN)
    if asks:
        said.append(f"JobOS asks {front.named(asks)} which windows are private, and their place "
                    "and title. It reads no page and changes nothing.")
    if told.get(SAFARI) == ALLOWED:
        said.append(f"JobOS has the permission of macOS that is called \"{permission().name}\". It "
                    "reads the titles of Safari's windows with it, and does nothing else.")
    if not_yet:
        said.append(waits(not_yet))
    return said + _what_is_recorded(told)


def _what_is_recorded(told: Mapping[str, str]) -> list[str]:
    """Whose private windows are, and why."""
    lacks = leave_out.recorded(told)
    new = [name for name in lacks if told[name] == UNASKED]
    off = [name for name in lacks if told[name] == REFUSED and name != SAFARI]
    return [*([refused(off)] if off else []),
            *([refused_by_safari()] if told.get(SAFARI) == REFUSED else []),
            *([recorded(new)] if new else [])]


def after_another_build(dirs: paths.Dirs) -> list[str]:
    """What is said where a build of the application has taken the place of one from which it
    differs for macOS, which has forgotten then what it allowed that one. Nothing where the person
    had not said yes to Safari, or their list cannot be read."""
    try:
        found = leave_out.current(dirs)
    except leave_out.Unreadable:
        return []
    if not (found.private and found.ask_safari):
        return []
    return ["That includes the titles of Safari's windows: its private windows are recorded like "
            f"any other window from now on. {COMMAND} asks about it again."]


def in_the_status(told: Mapping[str, str] | None) -> list[str]:
    """The same in the one row of `jobos client status`."""
    if told is None:
        return []
    said = f"Private windows of {front.named(leave_out.browsers('cut', told))} are left out."
    lacks = leave_out.recorded(told)
    return [said + (f" Those of {front.named(lacks)} are recorded like any other window: `jobos "
                    "client leave-out` says why." if lacks else "")]


# -- the questions ---------------------------------------------------------------------------------

def _knows(dirs: paths.Dirs) -> None:
    """The person is told whose private windows are recorded, or asked about it, so that no update
    says it to them any more and no setup asks them again."""
    from jobos.client import told           # which has the sentence from here

    told.remember(dirs, [told.of_private_windows([SAFARI, *BY_EVENT])])


def is_open(dirs: paths.Dirs) -> bool:
    """Whether nobody has asked the person about these windows yet, nor told them of them since
    JobOS records."""
    from jobos.client import told

    return not told.knows(dirs, told.of_private_windows([SAFARI, *BY_EVENT]))


def at_the_setup(dirs: paths.Dirs, terminal, asks: bool, records: bool = True) -> bool:
    """Ask the person about the browsers that JobOS may ask by an Apple Event, and say whose
    private windows are recorded all the same. Without `asks` nobody is asked, and whoever was asked
    once is not asked again. Before anything is recorded (`records`) it is said and not remembered,
    so the next setup asks. Returns whether there was anything to say."""
    try:
        told = _told(dirs)
    except ValueError:          # the setup has said what is wrong with the settings
        return False
    if told is None:
        return False
    lacks, asks = leave_out.recorded(told), asks and is_open(dirs)
    if lacks and records:
        _knows(dirs)
    new = [name for name in lacks if name in _where(told, UNASKED)]
    if new and asks:
        ask(dirs, terminal, new)
        told = {**told, **dict.fromkeys(new, OPEN)}     # what came of it has been said
    for sentence in _what_is_recorded(told):
        terminal.say(sentence)
    return bool(lacks)


def at_the_command(dirs: paths.Dirs, told: Mapping[str, str] | None) -> list[str]:
    """The same for `jobos client leave-out private on`, which asks about Safari too. A Ctrl-C is a
    no. Nobody is asked without a terminal, and the answer is what is said then: where the command
    asks."""
    from jobos.setup import Terminal        # which uses the module of the list itself

    names = leave_out.recorded(told)
    if not names:
        return []
    terminal = Terminal()
    if not terminal.interactive():
        return [f"For {front.named(names)}, run this command in a terminal of the Mac: it says "
                "what macOS asks of you there, and asks you first."]
    _knows(dirs)
    new, off = ([name for name in names if name in _where(told, state)]
                for state in (UNASKED, REFUSED))
    try:
        if new:
            ask(dirs, terminal, new)
        if off:
            terminal.say(refused(off))
        if SAFARI in names:
            ask_about_safari(dirs, terminal)
    except (KeyboardInterrupt, EOFError):
        print()     # below the question
        terminal.say(f"{COMMAND} asks this again.")
    return []


def ask(dirs: paths.Dirs, terminal, names: list[str]) -> None:
    """Say what JobOS asks these browsers and that macOS asks the person about it, ask them
    whether they want that, and have macOS ask about those that run. What came of it is said.
    `terminal` is the one of the setup."""
    them, several = front.named(names), len(names) > 1
    terminal.say()
    terminal.say(f"JobOS can leave the private windows of {them} out. For that it asks "
                 f"{'these browsers' if several else 'the browser'} which windows are private, and "
                 "their place and title. It reads no page and changes nothing.")
    terminal.say(f"macOS asks you once {'for each of them ' * several}whether JobOS may do that. "
                 "Choose Allow there. About a browser that does not run now it asks the first time "
                 "that it runs while JobOS records.")
    if terminal.choose(f"Leave the private windows of {them} out of the recording?",
                       [LEAVE_OUT, RECORD]) == 1:
        terminal.say(f"{COMMAND} asks this again.")
        return
    leave_out.ask_browsers(dirs)
    told = _has_macos_ask(dirs, terminal, names)
    for state, sentence in ((ALLOWED, left_out), (REFUSED, refused), (OPEN, waits)):
        if some := [name for name in names if told[name] == state]:
            terminal.say(sentence(some))


def left_out(names: list[str]) -> str:
    return f"Private windows of {front.named(names)} are left out from now on."


def _has_macos_ask(dirs: paths.Dirs, terminal, names: list[str]) -> dict[str, str]:
    """Have macOS ask about those of these browsers that run, where it has not yet, and answer what
    holds for each after that. Of one that does not run the application says what the recorder
    heard last, so the person is not told that macOS asks about it in any case."""
    from jobos.client.recorder import macos, supervisor

    app = macos.app_program(supervisor.load_config(supervisor.settings_path()))
    directory = leave_out.list_file(leave_out.kept_in(dirs)).parent

    def states(asks: bool) -> dict[str, str]:
        said = macos.browsers(app, directory, asks)
        # The application calls one `gone` that does not run and of which nothing is known.
        return {name: said.get(one, "gone") for one, name in leave_out.by_event().items()}

    said = states(False)
    new = [name for name in names if said[name] == OPEN]
    if new:
        terminal.say(f"macOS asks now about each of {front.named(new)} that is open."
                     if len(new) > 1 else f"If {new[0]} is open, macOS asks about it now.")
        said = states(True)
    return {name: OPEN if state == "gone" else state for name, state in said.items()}


def ask_about_safari(dirs: paths.Dirs, terminal) -> None:
    """Say what the permission is and what JobOS does with it, ask the person, and have macOS ask
    where they say yes. What came of it is said."""
    this = permission()
    terminal.say()
    terminal.say("Safari tells only a screen reader which of its windows are private. macOS lets "
                 f"a program hear that with a permission that it calls \"{this.name}\". It says of "
                 f"it: \"{this.says}\"")
    terminal.say("JobOS would do one thing with it: read the titles of Safari's windows. Without "
                 "it, private windows of Safari are recorded like any other window.")
    if terminal.choose("Let JobOS read these titles, so that it leaves Safari's private windows "
                       "out?", [NOT_NOW, this.yes]) == 0:
        terminal.say(f"{COMMAND} asks this again.")
        return
    leave_out.ask_safari(dirs)
    if _asks_for_the_titles(terminal):
        terminal.say(this.then)
        terminal.line(f"Press Enter once {this.done}, or to go on without it:")
    if _lets(dirs):
        terminal.say(left_out([SAFARI]))
    else:
        terminal.say("macOS does not let JobOS read these titles yet. Private windows of Safari "
                     f"are recorded like any other window, and are left out once {this.done}. "
                     "`jobos client leave-out` says how it is.")


def _asks_for_the_titles(terminal) -> bool:
    """Have macOS ask. False where it did not open the application, which is said."""
    from jobos.client.recorder import macos, supervisor

    app = macos.app_program(supervisor.load_config(supervisor.settings_path()))
    try:
        macos.ask_for_titles(app)
    except OSError as error:
        terminal.say(f"macOS did not open the helper application at {macos.bundle(app)}: {error}")
        return False
    if permission() is OVERRIDE:
        # From here on the application is among those that macOS offers there.
        macos.show_settings(PAGE)
    return True


def _lets(dirs: paths.Dirs, tries: int = 4) -> bool:
    """Whether macOS lets JobOS hear Safari now. A recorder that runs notices it within a second or
    two, and it alone can say that it does."""
    for left in reversed(range(tries)):
        if (_told(dirs) or {}).get(SAFARI) == ALLOWED:
            return True
        if left:
            time.sleep(1)
    return False
