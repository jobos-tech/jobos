"""The menu of the icon: every word of it, and how things stand while it is shown.

`icon.py` is the process of the icon, and a face draws it on each system. Neither knows a word of
the menu. `Menu.shown` reads how things stand from the files that other programs write, and gives
the state, by which a face chooses its picture, together with the whole menu. An item that does
something has a key, by which the face says that it was chosen:

    pause SECONDS     pause the recording for so long
    pause             pause it until the person resumes it
    resume            end the pause
    leave-out APP     leave an application out of what is recorded
    record APP        record it again
    delete DURATION   delete what was recorded in the last minutes: 5m, 15m or 1h
    page              open the server's page of today
    start             start the recorder, now and at every login
    allow             have the system ask whether JobOS may record the screen

An item without a key says something or has a menu below it, and one without a text is the line
between two groups.

Nothing is kept from one look to the next but what the running recorder can leave out, which its
capture module says and which takes longer to ask for than a file to read.
"""

from __future__ import annotations

import sys
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

from jobos import files, paths
from jobos.client import describe, pairing, run

FRONT_SECONDS = 30
"""For how long the note of the last look at the windows counts, `front/now.json`. Whoever looks
writes it every ten seconds at least."""

PAUSES = (("For 5 minutes", 300), ("For 15 minutes", 900), ("For 30 minutes", 1800),
          ("For an hour", 3600))

DELETIONS = (("Delete the last 5 minutes", "5m"), ("Delete the last 15 minutes", "15m"),
             ("Delete the last hour", "1h"))
"""The durations are those that `jobos client delete --last` takes."""

WHAT_GOES = ("Whole recordings of five minutes go, here and on the server. It cannot be undone.")
"""What a person reads before each of these. It stands in the place of a question."""

NOT_PAIRED = "Not paired. Pair this computer with: jobos client join SERVER CODE"
"""The sentence of `jobos client status`."""


def _item(text: str, key: str = "", items: tuple | list = ()):
    from jobos.client.icon import Item      # which uses this module itself

    return Item(text, key, tuple(items))


class Menu:
    """The menu for the copy of JobOS whose files are in `dirs`. `clock` is the time, and `system`
    names the system as `sys.platform` does."""

    def __init__(self, dirs: paths.Dirs, *, clock: Callable[[], float] = time.time,
                 system: str = sys.platform):
        self.dirs, self.clock, self.system = dirs, clock, system
        self._can: tuple[object, str, list[str]] | None = None

    def shown(self):
        """The state and the menu at this moment, as `icon.Shown`. A file that the system refuses,
        or that is not JSON, counts as one that is not there."""
        from jobos.client.cli import _held
        from jobos.client.icon import Shown

        now, known = self.clock(), _asked(pairing.load, self.dirs)
        status, front = _asked(self._status, otherwise={}), self._front(now)
        # A flag that is there and cannot be read pauses all the same: the recorder looks only
        # whether it is there.
        paused = _asked(pairing.whose_pause, self.dirs, otherwise="")
        state, sentence = describe.word(status, front, now, _held(self.dirs), paused, self.system)
        first = [_item(sentence)]
        if known is None:
            first.append(_item(NOT_PAIRED))
        elif (since := run.unanswered_since(self.dirs, known)) is not None:
            first.append(_item(f"The server has not answered since {_moment(since, now)}. What is "
                               "recorded waits on this computer."))
        does = [self._way_on(state, status, known, paused), _pause(),
                *self._what_is_left_out(state, status, front), _delete()]
        menu: list = []
        for group in (first, does, [self._page(known)]):
            there = [item for item in group if item is not None]
            menu += [_item("")] * bool(menu and there) + there
        return Shown(state, tuple(menu))

    def _status(self) -> dict:
        return _object(pairing.recorder_dir(self.dirs) / "status.json")

    def _front(self, now: float) -> dict:
        """What was seen at the last look at the windows. Empty where nobody has looked lately."""
        found = _asked(_object, self.dirs.state / "front" / "now.json", otherwise={})
        at = found.get("at")
        fresh = isinstance(at, (int, float)) and abs(now - at) <= FRONT_SECONDS
        return found if fresh else {}

    def _way_on(self, state: str, status: dict, known: pairing.Pairing | None,
                paused: str | None):
        """The item by which the recording goes on, where a click can do that.

        The pause of a deletion ends by itself, and the deletion cannot be finished where somebody
        ends it before. A computer that is not paired records nothing, also with a recorder.
        """
        if state == "paused" and pairing.persons(paused):
            return _item("Resume now", "resume")
        if state == "stopped" and known is not None:
            return _item("Start recording", "start")
        capture = status.get("capture")
        gate = capture.get("gate") if isinstance(capture, dict) else None
        if state == "cannot" and gate == "consent_needed":
            return _item("Allow it now", "allow")
        return None

    def _what_is_left_out(self, state: str, status: dict, front: dict) -> list:
        """The item for the application in front, None where there is none, and the menu that says
        what is left out.

        Where nothing is left out, on a desktop that tells no windows, no application is named:
        the list is kept there, and whoever read a name on it would trust in it.
        """
        from jobos.client import leave_out

        how, sentences = self._can_leave_out(status)
        listed = _asked(leave_out.current, self.dirs) if how else None
        said = [_item(sentence) for sentence in sentences]
        if listed is None:
            return [None, _item("What is left out", items=said) if said else None]
        names = list(dict.fromkeys(one.name for one in listed.brought))
        items = [_again(one) for one in listed.added]
        items += [_item(_brought(names))] * bool(names)
        items += [_item("")] * bool(items and said) + said
        looked = state in ("recording", "left_out")     # nobody looks while nothing is recorded
        return [_in_front(front, listed) if looked else None,
                _item("What is left out", items=items)]

    def _can_leave_out(self, status: dict) -> tuple[str, list[str]]:
        """How the recorder that wrote `status` leaves something out, empty where it does not, and
        the sentences that are true of it. It is asked once for each start of a recorder. Both are
        empty where nobody can say it, because the recorder's settings are damaged, and then it is
        asked again at the next look."""
        from jobos.client import leave_out

        recorder = status.get("pid"), status.get("started")
        if self._can is None or self._can[0] != recorder:
            found = _asked(lambda: (leave_out.how(self.dirs), leave_out.sentences(self.dirs)))
            if found is None:
                return "", []
            self._can = recorder, *found
        return self._can[1:]

    def _page(self, known: pairing.Pairing | None):
        """The last item: the page of today where the server runs on this computer, because it is
        shown to a browser there alone, and else where it opens.

        A server on this computer that does not run has no page, and then there is no item. What is
        the case says the line about a server that does not answer.
        """
        if known is None:
            return None
        if self.server(known) is not None:
            return _item("Open the page of today", "page")
        from jobos.server.run import reaches_only_this_computer

        if reaches_only_this_computer(known.server):
            return None
        return _item(f"The recordings go to {_host(known.server)}. Its page opens there with "
                     "`jobos server page`.")

    def server(self, known: pairing.Pairing) -> dict | None:
        """What the server that runs on this computer wrote about itself, where it is the one of
        the pairing `known`. It is not asked, which takes longer than the menu has.

        The address of the pairing tells it: a loopback one, or the one that the server listens on.
        One that was paired by another name of this computer counts as being elsewhere.
        """
        from jobos.server import running
        from jobos.server.run import reaches_only_this_computer

        found = _asked(_object, running.state_file(self.dirs), otherwise={})
        pid, port = found.get("pid"), found.get("port")
        if not isinstance(pid, int) or port != _port(known.server) or not running.alive(pid):
            return None
        here = reaches_only_this_computer(known.server) or found.get("host") == _host(known.server)
        return found if here else None


def _asked(question: Callable, *arguments: Any, otherwise: Any = None) -> Any:
    """The answer to `question`, and `otherwise` where a file that it needs is refused by the
    system or is damaged."""
    try:
        return question(*arguments)
    except (OSError, ValueError):
        return otherwise


def _object(path: Path) -> dict:
    """The JSON object in a file, an empty one where it holds none."""
    found = files.read_json(path)
    return found if isinstance(found, dict) else {}


def _moment(at: float, now: float) -> str:
    """A moment to the minute by this computer's clock, with its date unless that is today's."""
    there, today = time.localtime(at), time.localtime(now)
    return time.strftime("%H:%M" if there[:3] == today[:3] else "%Y-%m-%d %H:%M", there)


def _host(server: str) -> str:
    return _asked(lambda: urlsplit(server).hostname) or server


def _port(server: str) -> int | None:
    return _asked(lambda: urlsplit(server).port)


def _pause():
    return _item("Pause", items=[*(_item(text, f"pause {seconds}") for text, seconds in PAUSES),
                                 _item("Until I resume", "pause")])


def _delete():
    """The deletions ask no further question: the way to them leads past the line that says what
    goes."""
    return _item("Delete the last minutes", items=[
        _item(WHAT_GOES), *(_item(text, f"delete {last}") for text, last in DELETIONS)])


def _in_front(front: dict, listed):
    """The item for the application in front, None where nobody knows which it is.

    One that JobOS brings has none. With a single click a password manager would be recorded, and
    `jobos client leave-out remove` says first what that means.
    """
    one = front.get("front")
    app, name = (one.get("app"), one.get("name")) if isinstance(one, dict) else (None, None)
    if not (isinstance(app, str) and app and isinstance(name, str) and name):
        return None
    for added in listed.added:
        if added.app.casefold() == app.casefold():
            return _again(added)
    if any(brought.app.casefold() == app.casefold() for brought in listed.brought):
        return None
    return _item(f"Leave out {name} from now on", f"leave-out {app}")


def _again(one):
    """The item that takes an application off the person's list."""
    return _item(f"Record {one.name} again", f"record {one.app}")


def _brought(names: list[str]) -> str:
    """What JobOS leaves out by itself, in one line: two names, and the number of the others."""
    said = (f"{names[0]}, {names[1]} and {len(names) - 2} more" if len(names) > 2
            else " and ".join(names))
    return f"{said}, which JobOS brings"
