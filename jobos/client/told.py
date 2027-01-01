"""What a person is told of what JobOS records on this computer, and what of it they were told.

They have said yes to the recording at the setup, which tells them before that. A newer JobOS can
record more than they said yes to, and an update asks nothing. So `jobos update` says at its end
what they were not told yet. The setup and the update take it from `now`: that the window in front
is noted, which of several screens are recorded, and what is left out of the pictures. On a Mac an
update adds whose private windows are recorded (`of_private_windows`). The setup asks about these,
once the recording has begun, and an update asks nothing.

Each of these is said once, however often JobOS is updated. A file in the state directory remembers
it as a digest for each, which tells nobody what is recorded here, and what a newer JobOS adds is
said by itself. Whoever words a sentence anew has it said once more to everybody. The file also
remembers what the setup of a Mac says of the banners (`banners_mac`), which no update says.

What the setup asks a person is remembered in the same way, so nobody who has answered is asked
again. What was said while nothing could be recorded yet is not: the person may have chosen Deny a
moment before, and the next setup asks them then.
"""

from __future__ import annotations

import contextlib
import hashlib
from typing import Callable, Iterable, NamedTuple

from jobos import files, paths
from jobos.client import leave_out, leave_out_cli, private_mac, screens_cli
from jobos.client.recorder import front, screens

FILE = "told.json"
"""The file in the state directory, which has the digests under `told`."""

FIRST = ("This update says for the first time what JobOS records on this computer, and it can be "
         "more than before:")
CHANGED = "What JobOS records on this computer has changed since you were last told:"
"""What stands above the sentences after an update: where nothing is known of what the person was
told, and where something is."""

MANAGERS = ("Password managers are left out of the pictures from the start, and you can add other "
            "applications: `jobos client leave-out`.")
"""What is said where the capture module leaves applications out."""

BY_TITLE = ("A website or a document is left out by words in its title: `jobos client leave-out "
            "add --title WORDS`.")
"""What is said behind it. Nothing is recorded otherwise since JobOS can do that, so what a person
was told is known by the sentence above alone, and no update says it all once more."""


class Thing(NamedTuple):
    """Something that a person is told."""

    text: str
    """What they read, as it is on this computer at this moment."""

    known_by: str
    """The sentence whose digest is remembered. It is another one than the text where that goes by
    the moment, as by where the second screen stands: whoever takes a laptop to its dock and back
    would read at each update that something has changed. So would whoever switches the titles off
    and on, which they know."""

    chosen: bool = False
    """Whether it is so because the person wants it so. Then they know it, and no update says it."""


class Now(NamedTuple):
    """What there is to say on this computer at this moment. A part is empty where there is nothing
    to say of it, and where a settings file that it goes by cannot be read."""

    windows: list[Thing]
    screens: list[Thing]
    left_out: list[Thing]


def now(dirs: paths.Dirs) -> Now:
    """What a person is told now. The capture module and the desktop are asked once."""
    windows, several, left_out = [], [], []
    with contextlib.suppress(ValueError):
        how, said = leave_out.asked(dirs)
        # Whoever judges the pictures by the list of what is left out writes the log of the windows
        # too, so there is one where the module leaves something out.
        windows = of_the_log(dirs) if how else []
        # That nothing is left out has several wordings. The status always has the one of today.
        left_out = [Thing(f"{MANAGERS} {BY_TITLE}", MANAGERS) if how
                    else Thing(" ".join(said), front.NO_WINDOWS)]
    with contextlib.suppress(ValueError):
        several = [Thing(said, screens_cli.CHANGED_BY[screens.ALL], screens_cli.has_chosen(dirs))
                   for said in screens_cli.at_the_setup(dirs)]
    return Now(windows, several, left_out)


def of_the_log(dirs: paths.Dirs) -> list[Thing]:
    """What is said of the log of the windows, for a computer that has one, or that gets it with
    GNOME's extension. Nothing where the person's list cannot be read, which says whether the log
    keeps the titles."""
    try:
        titles = leave_out.current(dirs).titles
    except leave_out.Unreadable:
        return []
    return [Thing(leave_out_cli.NOTED[titles], leave_out_cli.NOTED[True])]


def of_private_windows(names: list[str]) -> Thing:
    """That those of these browsers are recorded on a Mac until the person lets JobOS ask them. A
    browser that is installed later makes it nothing new."""
    every = [leave_out.SAFARI, *leave_out.BY_EVENT]
    return Thing(private_mac.recorded(names), private_mac.recorded(every))


def tell(dirs: paths.Dirs, several: bool, say: Callable[[str], None],
         records: bool = True) -> None:
    """Say at the end of an update what the person was not told yet, and remember it. `several` is
    whether a recorder from before the update had noted that it records several screens. The JobOS
    that brought this file did not find it there, and goes by that note once: the person was told of
    their screens then, by an earlier update, the setup or the status.

    `records` is False where macOS does not let the recorder have the screen. Of the private windows
    nothing is said then, because nothing is recorded: the next setup asks about them, or an update
    says it once JobOS records.

    Nothing is said and nothing remembered where a settings file cannot be read, which the status
    says, and on Linux while nobody is logged in at the screen: which desktop it will be, and what
    that tells of its windows, is not known before."""
    found = now(dirs)
    if not found.left_out or not _is_readable(dirs) or _nobody_is_there():
        return
    known = _remembered(dirs)
    knows = {_digest(screens_cli.CHANGED_BY[screens.ALL])} if known is None and several else set()
    knows |= known or set()
    every = [*found.windows, *found.screens, *found.left_out]
    with contextlib.suppress(ValueError):
        if records and (names := private_mac.unasked(dirs)):
            every.append(of_private_windows(names))
    news = [one.text for one in every if not one.chosen and _digest(one.known_by) not in knows]
    for line in news and [FIRST if known is None else CHANGED, *news]:
        say(line)
    _remember(dirs, known, knows | {_digest(one.known_by) for one in every})


def remember(dirs: paths.Dirs, things: Iterable[Thing]) -> None:
    """Remember that the person was told these."""
    known = _remembered(dirs)
    _remember(dirs, known, (known or set()) | {_digest(one.known_by) for one in things})


def knows(dirs: paths.Dirs, thing: Thing) -> bool:
    """Whether the person was told this, or asked about it."""
    return _digest(thing.known_by) in (_remembered(dirs) or set())


def _remember(dirs: paths.Dirs, known: set[str] | None, knows: set[str]) -> None:
    """Without room on the disk it is not remembered, and the next update says it again."""
    if knows != (known or set()):
        with contextlib.suppress(OSError):
            files.write_json(dirs.state / FILE, {"told": sorted(knows)}, private=True)


def _remembered(dirs: paths.Dirs) -> set[str] | None:
    """The digests of what the person was told, and None where nothing is known of it."""
    try:
        found = files.read_json(dirs.state / FILE)
    except OSError:
        return None
    digests = found.get("told") if isinstance(found, dict) else None
    is_whole = isinstance(digests, list) and all(isinstance(one, str) for one in digests)
    return set(digests) if is_whole else None


def _digest(sentence: str) -> str:
    return hashlib.sha256(sentence.encode()).hexdigest()


def _is_readable(dirs: paths.Dirs) -> bool:
    """Whether the person's list of what is left out can be read."""
    try:
        leave_out.current(dirs)
    except leave_out.Unreadable:
        return False
    return True


def _nobody_is_there() -> bool:
    from jobos.client.recorder import linux

    return leave_out.SYSTEM == "linux" and linux.local_session()[1] == "none"
