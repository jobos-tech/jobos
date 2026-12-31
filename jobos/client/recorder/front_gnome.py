"""The look at the windows of a GNOME desktop on Wayland (`jobos.client.recorder.front` says what a
look is for).

GNOME tells no program which windows are open. JobOS brings an extension of its shell that does
(`gnome_shell/extension.js`), and that one is asked here on the session bus. GNOME takes a new
extension up at the next login.

The compositor knows by itself which windows can be seen, and the extension passes that on for each:
whether some of it is drawn where no other window covers it, and whether a copy of it is on the
screen, as in the overview, with Alt+Tab or while one workspace slides away for another. So no
window hides another in this look, and one of which nothing can be seen has no place.

A window at the top bar or at the dock is one that the compositor takes for seen whatever lies in
front of it. There the extension looks at the picture of the window in front, which costs the
desktop some work. So it does that only for the windows that JobOS names (`LOOK`).

Without the extension, with one that GNOME has switched off or that has failed, and on every other
desktop, the look raises `OSError`. It is a `TimeoutError` where no answer came in time.
"""

from __future__ import annotations

import json
import re
import struct
import time
from dataclasses import dataclass, replace

from jobos.client.recorder import front
from jobos.client.recorder.front_x11 import Bus

LIST = "org.gnome.Shell", "/tech/jobos/Windows", "tech.jobos.Windows1", "List"
"""Whom the question goes to, the object, its interface and the method, as the extension has them.
Its answer is a text in JSON: under `windows` a list of them from front to back, and under `idle`
for how many seconds nobody has touched a key or the mouse, where the desktop knows that."""

LOOK = (*LIST[:3], "Look")
"""The same question with the numbers of some windows, a list in JSON. Of these the answer says also
where the compositor does not know it that a window in front hides them."""

VERSION = ("org.gnome.Shell", "/org/gnome/Shell", "org.freedesktop.DBus.Properties", "Get",
           "org.gnome.Shell", "ShellVersion")
"""The question which GNOME it is, whose answer is a text such as 48.7 or 50.beta."""

ABSENT = "the extension of GNOME that JobOS brings gives no answer"
"""How the reason begins with which a look fails."""

ANSWER_SECONDS = 1.0
"""How long the shell gets for an answer. It gives one between two pictures that it draws, and a
busy computer can take its time for a picture."""

GONE_SECONDS = 0.5
"""How long a picture can still show a window after the first look that does not have it any more
(`front.Judge`). GNOME takes a window off its list when it is closed, and lets it fade out for 0.15
seconds after that. A window that is minimized stays on the list until the last of it is gone."""

NOWHERE = 0, 0, 0, 0
"""The place of a window of which nothing can be seen."""

EVERYWHERE = -(1 << 20), -(1 << 20), 1 << 21, 1 << 21
"""The place of a window of which a copy is on the screen. Where that is, nobody asks."""


@dataclass(frozen=True)
class Shown:
    """What the extension tells of a window."""

    window: front.Window
    """The application is the first name that the desktop has for it."""
    names: tuple[str, ...]
    """The other names, each once and without regard to case."""

    def rows(self) -> list[front.Window]:
        """The window once for each name, because a list can name it by any of them. One row alone
        says that it is in front."""
        return [*(replace(self.window, app=name, front=False) for name in self.names), self.window]


class Desktop:
    """A GNOME desktop with the extension of JobOS. Several threads may use it."""

    def __init__(self) -> None:
        self.bus = Bus(ANSWER_SECONDS)
        self.known: dict[int, float] = {}       # since when a look knows each window, seen or not
        self.numbers: set[int] = set()          # the windows for which `LOOK` is asked
        self.idle: float | None = None
        """For how many seconds nobody had touched a key or the mouse at the last look. None where
        the desktop did not tell it."""

    def close(self) -> None:
        self.bus.close()

    def look(self, concerns=lambda row: False) -> list[front.Window]:
        """The windows that are on the desktop at this moment, from front to back, with a row for
        each name (`Shown.rows`). Raises OSError where the extension does not tell them."""
        return [row for one in self.windows(concerns) for row in one.rows()]

    def windows(self, concerns=lambda row: False) -> list[Shown]:
        """What is known of each window, once each. `concerns` says of a row whether it matters that
        its window can be seen."""
        with self.bus.lock:
            found = self.told()
            numbers = {one.window.number for one in found if any(map(concerns, one.rows()))}
            if not numbers <= self.numbers:     # nobody has asked for one of these yet
                self.numbers = numbers
                found = self.told()
            self.numbers = numbers
            return found

    def told(self) -> list[Shown]:
        """The answer of the extension, window by window."""
        self.idle = None
        said = self.ask()
        now = time.monotonic()
        try:
            there = said["windows"]
            self.known = {one["id"]: self.known.get(one["id"], now) for one in there}
            found = [shown(one, now - self.known[one["id"]] < front.HOLD_SECONDS
                           and not is_a_menu(one)) for one in there]
            idle = said.get("idle")
        except (LookupError, TypeError, ValueError, AttributeError) as error:
            raise OSError(f"{ABSENT} that can be read") from error
        self.idle = idle if isinstance(idle, (int, float)) else None
        return found

    def ask(self) -> dict:
        """The answer of the extension."""
        try:
            if self.bus.socket is None:
                self.bus.connect()
            [said] = self.bus.ask([(*LOOK, json.dumps(sorted(self.numbers))) if self.numbers
                                   else LIST])
            if self.bus.refused and self.numbers:
                # The extension of an older JobOS runs until the next login, and has `LIST` alone.
                [said] = self.bus.ask([LIST])
            [length] = struct.unpack_from("=I", said)
            text = said[4:4 + length].decode("utf-8", "replace")
            if self.bus.refused:
                raise OSError(text)
            return json.loads(text)
        except (OSError, ValueError, struct.error) as error:
            # The next look opens a new connection, so an answer that comes late is lost.
            self.bus.close()
            kind = TimeoutError if isinstance(error, TimeoutError) else OSError
            raise kind(f"{ABSENT}: {error}") from error


def is_a_menu(one: dict) -> bool:
    """Whether this is a menu or a tip of another window: it has no class, and the window that it
    belongs to, whose names the extension puts behind its own, has one. A browser never says of a
    menu whether it is private. That window says it for both, and it is there for as long."""
    own, others = one["apps"][:2], one["apps"][4:6]
    return not any(own) and any(others)


def shown(one: dict, new: bool) -> Shown:
    """A window from what the extension says of it."""
    names: dict[str, str] = {}
    *given, file = one["apps"]      # the last one is the name of the application's desktop file
    for name in (*given, (file or "").removesuffix(".desktop")):
        # The shell gives a window without a desktop file a number for a name.
        if name and not name.startswith("window:"):
            names.setdefault(name.lower(), name)
    app, *others = names.values() or [""]
    left, top, width, height = one["box"]
    box = EVERYWHERE if one["copied"] else (left, top, width, height) if one["shows"] else NOWHERE
    # The extension of an older JobOS runs until the next login. It leaves the name out for a window
    # without an application.
    return Shown(front.Window(app, one.get("name") or app, one["title"] or "", box, False,
                              one["front"], new=new, number=one["id"]), tuple(others))


def there() -> bool | None:
    """Whether the extension answers on this desktop at this moment. False is the desktop's own word
    that it has none. None where nobody has said so, which tells nothing of the extension: no answer
    came in time, the connection broke, or what came cannot be read."""
    desktop = Desktop()
    try:
        desktop.windows()
        return True
    except OSError:
        return False if desktop.bus.refused else None
    finally:
        desktop.close()


def version() -> int:
    """Which GNOME has the desktop of this account, such as 48. 0 where it is another desktop."""
    bus = Bus(ANSWER_SECONDS)
    try:
        bus.connect()
        [said] = bus.ask([VERSION])
        found = None if bus.refused else re.search(rb"\d+", said)
        return int(found[0]) if found else 0
    except OSError:
        return 0
    finally:
        bus.close()
