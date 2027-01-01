"""The menu of the icon: every word of it, how things stand, and what a click does.

`icon.py` is the process of the icon, and a face draws it on each system. Neither knows a word of
the menu. `Menu.shown` reads how things stand from the files that other programs write, and gives
the state, by which a face chooses its picture, together with the whole menu. An item that does
something has a key, by which the face says that it was chosen, and `Menu.choose` does it:

    pause SECONDS     pause the recording for so long
    pause             pause it until the person resumes it
    resume            end the pause
    leave-out APP     leave an application out of what is recorded
    record APP        record it again
    delete DURATION   delete what was recorded in the last minutes: 5m, 15m or 1h
    tasks             open the server's page at the tasks of the job
    page              open the server's page of today
    start             start the recorder, now and at every login
    allow             have the system ask what JobOS may record
    microphone        open the page of the system's settings on which the microphone is allowed

An item without a key says something or has a menu below it, and one without a text is the line
between two groups.

Deleting, starting, allowing and opening a page take longer than a moment. Each is a program of
its own, a command of JobOS but for the pages, for which this module is the program
(`open_the_page`, `open_the_settings`).

Of how things stand two things alone are kept from one look to the next. One is what the running
recorder can leave out, which its capture module says and which takes longer to ask for than a file
to read. The other is how many tasks are the person's, for as long as the menu can lie open: the
panels of Linux draw an open menu anew where one of its items has changed, and the number can change
each minute.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from typing import Any, Callable
from urllib.parse import urlsplit

import jobos
from jobos import files, paths, talk
from jobos.client import describe, pairing, run
from jobos.client.recorder import screens

PAUSES = (("For 5 minutes", 300), ("For 15 minutes", 900), ("For 30 minutes", 1800),
          ("For an hour", 3600))

DELETIONS = (("Delete the last 5 minutes", "5m"), ("Delete the last 15 minutes", "15m"),
             ("Delete the last hour", "1h"))
"""The durations are those that `jobos client delete --last` takes."""

WHAT_GOES = ("Whole recordings of five minutes go, here and on the server. It cannot be undone.")
"""What a person reads before each of these. It stands in the place of a question."""

NOT_PAIRED = "Not paired. Pair this computer with: jobos client join SERVER CODE"
"""The sentence of `jobos client status`."""

FAILED = {"delete": "JobOS has not deleted everything", "start": "JobOS is not recording",
          "allow": "JobOS is not recording", "page": "JobOS could not open the page",
          "tasks": "JobOS could not open the page",
          "microphone": "JobOS could not open the settings"}
"""The title over what the program of a click has said where it did not do its work. Every title has
the name in it, because Windows signs a notification with the program that gives it, and that is
Python."""


MICROPHONE = {
    "darwin": ("Allow the microphone in System Settings",
               "x-apple.systempreferences:com.apple.preference.security?Privacy_Microphone"),
    "win32": ("Allow the microphone in Settings", "ms-settings:privacy-microphone"),
}
"""The item for a microphone that the person has kept from JobOS, on each system that asks about it,
and the address of the page to which it leads. No program can allow it."""

OPEN_SECONDS = 600
"""For how long the menu can lie open once a face has said that it opens, where nothing is chosen in
it. No face says that it was closed, because Xfce's panel does not tell. After that the menu follows
the number of the tasks again, and does not wait for the next opening: Xfce shows a menu that gets
an item at that moment in its size of before, with the item behind an arrow."""


def _item(text: str, key: str = "", items: tuple | list = ()):
    from jobos.client.icon import Item      # which uses this module itself

    return Item(text, key, tuple(items))


class Menu:
    """The menu for the copy of JobOS whose files are in `dirs`. `say` gives the person a word of
    the system with a title and a text. `clock` is the time, and `system` names the system as
    `sys.platform` does. Whoever has a menu calls it from one thread, and `say` is called there."""

    def __init__(self, dirs: paths.Dirs, say: Callable[[str, str], None], *,
                 clock: Callable[[], float] = time.time, system: str = sys.platform):
        self.dirs, self.say, self.clock, self.system = dirs, say, clock, system
        self._can: tuple[object, str, list[str]] | None = None
        self._count = 0                     # of the person's tasks, as the menu has it
        self._opened: float | None = None   # when, until something is chosen, which closes it
        self._names: dict[str, str] = {}
        self._browsers: dict[str, str] = {}
        self._at_work: dict[str, _Program] = {}

    def choose(self, key: str, token: str | None = None) -> None:
        """Do what the item with this key says, without waiting for it: `shown` says what came of
        a program once that has ended. What cannot be done at once is said here. With `open`, which
        a face sends when its menu is about to be seen, the number of the tasks is read. A key that
        no item has does nothing. `token` is what the desktop has given with the click, for the
        window that it opens."""
        from jobos.client import leave_out

        what, _, of = key.partition(" ")
        self._opened = None
        flag, name = pairing.paused_flag(self.dirs), self._names.get(of, of)
        if what == "pause":
            until = self.clock() + int(of) if of else None
            self._do("JobOS is not paused", pairing.pause, flag, until)
        elif what == "resume":
            self._do("JobOS is still paused", pairing.resume, flag)
        elif what == "leave-out":
            self._do(f"JobOS still records {name}", leave_out.add, self.dirs, of, name)
        elif what == "record":
            self._do(f"JobOS still leaves out {name}", self._record, of)
        elif what == "open":
            self._opened = self.clock()
            self._count = self._yours(self._opened)
        elif what in FAILED:
            self._do(FAILED[what], self._begin, key, token)

    def _record(self, app: str) -> None:
        """Take an application off the person's list, which goes by names. Where it is not there any
        more, because a command has taken it off since the menu was shown, nothing is to be done."""
        from jobos.client import leave_out

        for one in leave_out.current(self.dirs).added:
            if one.app == app:
                return leave_out.remove(self.dirs, one.name)

    def _do(self, title: str, action: Callable, *arguments: Any) -> None:
        try:
            action(*arguments)
        except (OSError, ValueError) as error:
            self.say(title, _sentences(_refusal(error)))

    def _begin(self, key: str, token: str | None) -> None:
        """Start the program of a click. While that of an earlier click on the same item is at
        work, nothing is started.

        The question about the screen is asked again with every click. A person can have closed it,
        and the program of the click before waits for their answer for minutes."""
        what, _, last = key.partition(" ")
        if key in self._at_work:
            if what != "allow":
                return
            self._at_work.pop(key).end()
        self._at_work[key] = _Program({
            "delete": ["jobos", "client", "delete", "--last", last, "--yes"],
            "start": ["jobos", "client", "autostart", "on"],
            "allow": ["jobos", "client", "allow"],
            "microphone": ["jobos.client.icon_menu", "microphone"],
            "tasks": ["jobos.client.icon_menu", "tasks"],
            "page": ["jobos.client.icon_menu"]}[what], token if what in ("page", "tasks") else None)

    def _say_what_has_ended(self) -> None:
        for key, program in list(self._at_work.items()):
            if (ended := program.ended()) is not None:
                del self._at_work[key]
                if (word := _word(key, *ended)) is not None:
                    self.say(*word)

    def shown(self):
        """The state and the menu at this moment, as `icon.Shown`. A file that the system refuses,
        or that is not JSON, counts as one that is not there."""
        from jobos.client.cli import _held
        from jobos.client.icon import Shown

        self._say_what_has_ended()
        now, known = self.clock(), _asked(pairing.load, self.dirs)
        status, front = _asked(self._status, otherwise={}), self._front(now)
        # A flag that is there and cannot be read pauses all the same: the recorder looks only
        # whether it is there.
        paused = _asked(pairing.whose_pause, self.dirs, otherwise="")
        state, sentence = describe.word(status, front, now, _held(self.dirs), paused, self.system)
        first = [_item(sentence)]
        if known is None:
            first.append(_item(NOT_PAIRED))
        elif (still := run.standstill(self.dirs, known)) is not None:
            since = _moment(still.since, now)
            what = (f"refused the recordings since {since} and says: {still.refusal}"
                    if still.refusal is not None else f"not answered since {since}"
                    + ", and another program answers in its place" * bool(still.stranger))
            first.append(_item(f"The server has {what}. What is recorded waits on this computer."))
        does = [self._way_on(state, status, known, paused), *self._ways_to_more(state, status),
                _pause(), *self._what_is_left_out(state, status, front), _delete()]
        menu: list = []
        for group in (first, does, self._pages(known, now)):
            there = [item for item in group if item is not None]
            menu += [_item("")] * bool(menu and there) + there
        return Shown(state, tuple(menu))

    def _status(self) -> dict:
        return _object(pairing.recorder_dir(self.dirs) / "status.json")

    def _front(self, now: float) -> dict:
        """What was seen at the last look at the windows. Empty where nobody has looked lately.

        The recorder's settings name the directory. Where they cannot be read, it is looked for at
        the usual place, as the ring is (`pairing.ring_dir`)."""
        from jobos.client import leave_out

        state = _asked(leave_out.kept_in, self.dirs, otherwise=self.dirs.state)
        return leave_out.seen_now(state, now)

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
        if (state == "cannot" and isinstance(capture, dict)
                and capture.get("gate") == "consent_needed"
                and not describe.portal_is_silent(capture)):
            return _item("Allow it now", "allow")
        return None

    def _ways_to_more(self, state: str, status: dict) -> list:
        """The items that lead to where a person allows what the system keeps from JobOS, while it
        records the rest. The first line of the menu says what that is."""
        lets, items = describe.allowed(status), []
        if state not in ("recording", "left_out"):
            return items
        if lets.microphone == "unknown":
            items.append(_item("Allow the microphone now", "allow"))    # the system asks
        elif lets.microphone == "denied" and self.system in MICROPHONE:
            items.append(_item(MICROPHONE[self.system][0], "microphone"))
        if lets.asks and lets.screens[0] < lets.screens[1]:
            items.append(_item(screens.allow_the_others(*lets.screens), "allow"))
        return items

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
        names = [one.name for one in _once(listed.brought)]
        items = [item for one in _once(listed.added)
                 if (item := self._again(one, listed)) is not None]
        items += [_item(_brought(names))] * bool(names)
        told = leave_out.by_name(listed, self._said(front)) if leave_out.SYSTEM == "mac" else None
        whose = leave_out.whose(how, told) if listed.private else ""
        items += [_item(f"Private windows {whose}")] * bool(whose)
        items += [_item("")] * bool(items and said) + said
        looked = state in ("recording", "left_out")     # nobody looks while nothing is recorded
        return [self._in_front(front, listed) if looked else None,
                _item("What is left out", items=items)]

    def _said(self, front: dict) -> dict:
        """What macOS says of the browsers that JobOS asks which of their windows are private, as a
        look at the windows has last told it (`leave_out.seen_now`). Nobody looks during a pause."""
        if isinstance(front.get("browsers"), dict):
            self._browsers = front["browsers"]
        return self._browsers

    def _in_front(self, front: dict, listed):
        """The item for the application in front, None where nobody knows which it is."""
        one = front.get("front")
        app, name = (one.get("app"), one.get("name")) if isinstance(one, dict) else (None, None)
        if not (isinstance(app, str) and app and isinstance(name, str) and name):
            return None
        for left in (*listed.added, *listed.brought):
            if left.app.casefold() == app.casefold():
                return self._again(left, listed)
        self._names[app] = name
        return _item(f"Leave out {name} from now on", f"leave-out {app}")

    def _again(self, one, listed):
        """The item that takes an application off the person's list.

        One of JobOS's own has none, nor has one that the person has added under such a name. With
        a single click a password manager would be recorded. `jobos client leave-out remove` does
        it too, and says what that means.
        """
        if one.name.casefold() in {brought.name.casefold() for brought in listed.brought}:
            return None
        self._names[one.app] = one.name
        return _item(f"Record {one.name} again", f"record {one.app}")

    def _can_leave_out(self, status: dict) -> tuple[str, list[str]]:
        """How the recorder that wrote `status` leaves something out, empty where it does not, and
        the sentences that are true of it. It is asked once for each start of a recorder, and again
        where that says that it has changed, as on GNOME with Wayland. Both are empty where nobody
        can say it, because the recorder's settings are damaged, and then it is asked again at the
        next look."""
        from jobos.client import leave_out

        capture = status.get("capture")
        recorder = (status.get("pid"), status.get("started"),
                    capture.get("leaves_out") if isinstance(capture, dict) else None)
        if self._can is None or self._can[0] != recorder:
            found = _asked(leave_out.asked, self.dirs)      # on a Mac a program is started for it
            if found is None:
                return "", []
            self._can = recorder, *found
        return self._can[1:]

    def _pages(self, known: pairing.Pairing | None, now: float) -> list:
        """The last items: how many tasks are the person's, where there are any, and the page of
        today. Each opens the page where the server runs on this computer, because it is shown to a
        browser there alone, and else says where it opens.

        A server on this computer that does not run has no page, and then there is no item. What is
        the case says the line about a server that does not answer.
        """
        if known is None:
            return []
        if self._opened is None or not 0 <= now - self._opened < OPEN_SECONDS:
            self._count = self._yours(now)
        yours = (f"1 task of {known.job.get('slug')} is yours" if self._count == 1 else
                 f"{self._count} tasks of {known.job.get('slug')} are yours")
        if self.server(known) is not None:
            items = [_item(yours, "tasks"), _item("Open the page of today", "page")]
        else:
            from jobos.server.run import reaches_only_this_computer

            if reaches_only_this_computer(known.server):
                return []
            host = _host(known.server)
            items = [_item(f"{yours}. The page opens on {host} with `jobos server page`."),
                     _item(f"The recordings go to {host}. Its page opens there with "
                           "`jobos server page`.")]
        return items if self._count else items[1:]

    def _yours(self, now: float) -> int:
        """How many tasks are the person's, as the reader of the chats has kept it. No server is
        asked."""
        from jobos.client.reader import run as reader

        return reader.yours(self.dirs, now).count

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


def _once(entries) -> list:
    """One entry for each name. The list has one for each identifier of an application."""
    return list({one.name.casefold(): one for one in entries}.values())


def _brought(names: list[str]) -> str:
    """What JobOS leaves out by itself, in one line: two names, and the number of the others."""
    said = (f"{names[0]}, {names[1]} and {len(names) - 2} more" if len(names) > 2
            else " and ".join(names))
    return f"{said}, which JobOS brings"


# -- the programs of the clicks --------------------------------------------------------------

class _Program:
    """A module of this JobOS that runs as a program of its own, for a click.

    It has a session of its own, because launchd ends whatever is left of an agent's process group
    when the agent ends, and a deletion goes on without the icon. What it prints goes into files
    that have no name. So it never waits for somebody to read it, and what it leaves running, as
    the start of a recorder does on Windows, keeps nobody waiting for the end of its output.

    `token` is for the browser that the program starts. A desktop that gives one brings a window to
    the front by it alone: without it the page would open in a window behind the others."""

    def __init__(self, module: list[str], token: str | None = None):
        environment = dict(os.environ)
        if token is not None:
            environment["XDG_ACTIVATION_TOKEN"] = token
        # So that it finds this JobOS also where that was not installed but is run from a directory.
        environment["PYTHONPATH"] = os.pathsep.join(filter(None, [
            str(Path(jobos.__file__).resolve().parent.parent), environment.get("PYTHONPATH")]))
        self._outputs = tempfile.TemporaryFile(), tempfile.TemporaryFile()
        try:
            self.child = subprocess.Popen(
                [sys.executable, "-P", *(["-B"] if sys.dont_write_bytecode else []), "-m",
                 *module],
                stdin=subprocess.DEVNULL, stdout=self._outputs[0], stderr=self._outputs[1],
                env=environment, **talk.own_group())
        except OSError:
            self._close()
            raise

    def ended(self) -> tuple[int, str, str] | None:
        """Its status and what it has printed to its output and to its error output. None while it
        is at work. It can be asked once."""
        status = self.child.poll()
        if status is None:
            return None
        for output in self._outputs:
            output.seek(0)
        out, err = (output.read().decode("utf-8", "replace") for output in self._outputs)
        self._close()
        return status, out, err

    def end(self) -> None:
        """End it now. A program that waits for the person does nothing first when it is told to
        end, so this returns at once."""
        self.child.terminate()
        self.child.wait()
        self._close()

    def _close(self) -> None:
        for output in self._outputs:
            output.close()


def _word(key: str, status: int, out: str, err: str) -> tuple[str, str] | None:
    """The title and the text that are said once the program of a click has ended: what the command
    itself printed. None where nothing is said, because the person sees what came of the click."""
    what = key.partition(" ")[0]
    trouble = _sentences(err)
    if what == "delete":
        lines = out.splitlines()
        # What it was about to do stands before these lines, and what stays as it was behind them.
        came = [line for line in lines if line.startswith(_CAME_OF_IT)]
        further = [_SECONDS.sub("", line) for line in lines
                   if line.startswith(describe.WENT_WHOLE)]
        if status == 0:
            return "JobOS", _in_one_sentence(came) or " ".join([*came, *further] or lines)
        trouble = " ".join(filter(None, [*came, trouble, *further]))
    elif status == 0:
        return None
    elif what == "allow" and err.startswith(_MACOS_ASKS):
        # This title needs no name: on a Mac the notification and the bubble are JobOS's own.
        return "macOS asks you now", _answers(err)
    return FAILED[what], trouble or f"It ended with the status {status} and did not say why."


_MACOS_ASKS = "jobos: somebody at the Mac has to answer: "
"""How `jobos client allow` begins while questions of macOS stand on the screen."""


def _answers(err: str) -> str:
    """What the person answers macOS, by the questions that `jobos client allow` has named. The
    command speaks to whoever passes its words on, and the icon to the person who has clicked."""
    from jobos.client import cli

    return " ".join(answer for question, answer in (
        (cli.MACOS_MICROPHONE, "Choose Allow for the microphone."),
        # macOS asks about the screen once, and opens the list by itself from then on.
        (cli.MACOS_SCREEN, "Open System Settings, turn JobOS on in the list there and give the "
                           "password of your account. Then choose Allow for the private window "
                           "picker, and Later for Quit & Reopen. It records a few seconds after "
                           "your last answer."))
        if question in err)


_CAME_OF_IT = "Deleted", "Nothing of that time ", "The server has nothing "
"""How the lines of `jobos client delete` begin that say what it has deleted, here and on the
server."""

_MINUTE = r"((?:\d{4}-\d\d-\d\d )?\d\d:\d\d):\d\d"

_SECONDS = re.compile(r"(?<=\d\d:\d\d):\d\d")

_EVERYTHING = re.compile(rf"Deleted: everything from {_MINUTE} to {_MINUTE}, ([^.]*)\."
                         rf"(?: {describe.WENT_WHOLE} (?:from {_MINUTE} on)?(?: and )?"
                         rf"(?:up to {_MINUTE})? went too\.)?")

_MORE = re.compile(rf"Deleted on the server: \d+ recordings?(?:,? [^;]*,)? "
                   rf"from {_MINUTE} to {_MINUTE}(.*)\.")


def _in_one_sentence(came: list[str]) -> str:
    """What a deletion has deleted of which nothing is left, as the command says it first and to
    the minute: the time that was asked for, and how far beyond it a part went, where that is
    another minute. What went is not counted, and the words that were read from the recordings and
    the log of the windows are not named, because they are a part of what was recorded. Between the
    two sentences stands what the command says of meetings, and behind them what no deletion
    reaches. Empty where the command does not say it."""
    everything = next(filter(None, map(_EVERYTHING.fullmatch, came)), None)
    if everything is None:
        return ""
    first, last, where, begins, ends = everything.groups()
    more = next(filter(None, map(_MORE.fullmatch, came)), None)
    lost, _, stays = (more[3] if more else "").partition(". ")
    return " ".join(filter(None, [
        f"Deleted: everything from {first} to {last}, {where}{lost}.",
        describe.went_whole(begins if begins != first else None, ends if ends != last else None),
        stays and f"{stays}."]))


def _sentences(error: str) -> str:
    """The lines of an error, each as a sentence with a capital at its beginning and a full stop at
    its end. It has neither where a command prints it, behind the command's own name. A name such
    as macOS, a path, an address and a command in backticks stay as they are."""
    said = []
    for line in filter(None, map(str.strip, error.splitlines())):
        line = line.removeprefix("jobos: ")
        first = line.partition(" ")[0]
        if first.isalpha() and first.islower():
            line = first.capitalize() + line[len(first):]
        said.append(line if line.endswith((".", ":")) else f"{line}.")
    return " ".join(said)


def _refusal(error: Exception) -> str:
    """What a person is told of an error, in the system's own words where it is the system's."""
    return isinstance(error, OSError) and paths.refused(error) or str(error)


def open_the_page(dirs: paths.Dirs, system: str = sys.platform, view: str = "timeline") -> int:
    """The program of "Open the page of today": have this computer's browser open the server's page
    as `jobos server page --open` does, at the timeline of this computer's job. The day is today by
    the clock of the job, because the page reads it by that one. With "tasks" as the `view` it is
    that of the item about the tasks. Returns the status."""
    import sqlite3

    from jobos.server import clock, page, running
    from jobos.server import run as server_run
    from jobos.server.store import Store, StoreError

    if system == "linux":
        # The icon starts at login, before the desktop has told of the display that a browser needs.
        from jobos.client.recorder import linux

        os.environ.update(linux.display_environment())
    try:
        known = pairing.load(dirs)
        if known is None or running.find(dirs) is None:
            raise ValueError("the server does not run on this computer, or does not answer")
        words = {"job": known.job["slug"], "view": view}
        if view == "timeline":
            store = Store(server_run.store_path(dirs))
            try:
                words["day"] = clock.of(store, known.job["slug"]).date(time.time())
            finally:
                store.close()
        _, opened = page.show(dirs, **words)
        if not opened:
            raise ValueError("no browser could be started. `jobos server page` prints an address "
                             "to open in one")
    except (OSError, ValueError, StoreError, sqlite3.Error) as error:
        print(f"jobos: {_refusal(error)}", file=sys.stderr)
        return 1
    return 0


def open_the_settings(system: str = sys.platform) -> int:
    """The program of the item about the microphone: open the page of the system's settings on which
    the person allows it (`MICROPHONE`). Returns the status."""
    _, address = MICROPHONE[system]
    try:
        if system == "darwin":
            from jobos.client.recorder import macos

            macos.show_settings(address)
        else:
            os.startfile(address)
    except OSError as error:
        print(f"jobos: {_refusal(error)}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(open_the_settings() if "microphone" in sys.argv[1:] else
             open_the_page(paths.dirs(), view="tasks" if "tasks" in sys.argv[1:] else "timeline"))
