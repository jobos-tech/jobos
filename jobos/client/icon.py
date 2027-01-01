"""JobOS's icon: a process of its own, which shows what the recorder does and says when nothing is
recorded.

It is no part of the recorder, because it has to be there when the recorder is not, and because a
fault in it must not end a recording. What it shows and says it has read from files that others
write (`jobos.client.watch`). It keeps nothing but a note of itself and which replies it has said to
be ready (`SAID`). So it can be ended at any moment, and nothing is lost.

What the person sees is the work of a face, a program for each system that knows no rule and no word
of JobOS. The two talk over pipes, in lines of one JSON object each:

    to the face      {"show": {"state": "paused", "menu": [["text", "key", [...]], ...]}}
                     {"say": {"title": "...", "text": "...", "keep": true}}
                                                 a notification. With `keep` it is true later as
                                                 well, and the face keeps it while the system shows
                                                 none
                     {"ask": true}               on a Mac, once: have macOS ask whether it may show
                                                 the notifications of JobOS
    from the face    {"chosen": "pause 1800"}    the key of what was chosen in the menu. Before the
                                                 menu is seen it is "open", which a `show` answers
                     {"token": "..."}            on Linux, what the desktop gives with a click that
                                                 is chosen next (`Face.token`)
                     {"idle": 3.2}               every fifteen seconds, those since the last key or
                                                 movement of the mouse. It is null where nobody
                                                 tells them
                     {"place": true}             whether the desktop has a place for an icon, once
                                                 and again when that changes
                     {"said": false}             on Windows, that a notification without `keep` was
                                                 not shown, as while a program fills the screen
                     {"notifications": "asked"}  on a Mac, how macOS stands on the notifications of
                                                 JobOS, likewise (`NOTIFICATIONS`)

On a Mac the face is the helper application, because macOS shows the icons and the notifications of
applications alone. launchd starts it, and it has this program as its child. On another system this
program starts the face. Each of the two ends when the other one has.

`jobos client icon on|off|status` is about the entry that starts the icon at login. It is one more
role of `jobos.autostart`, and comes and goes with the recorder's.
"""

from __future__ import annotations

import argparse
import contextlib
import functools
import importlib
import json
import logging
import os
import queue
import signal
import subprocess
import sys
import tempfile
import threading
import time
import traceback
from pathlib import Path
from typing import Any, BinaryIO, Callable, NamedTuple

from jobos import about, autostart, files, logfile, paths, zone
from jobos.client import pairing, watch

PASS_SECONDS = 2.0
"""How old what the icon shows can be."""

IDLE_SECONDS = 60.0
"""For how long that counts which the face has told of the last key. It tells it every fifteen
seconds."""

END_SECONDS = 10
"""How long the face that the icon has started may take to end."""

STOP_SECONDS = END_SECONDS + 5
"""How long the icon may take, which waits for its face."""

ASK_SECONDS = 90
"""For how long JobOS has recorded, as this icon has seen, before macOS asks about the
notifications. Until then the person answers macOS's questions about the recording. The last one of
them offers to quit JobOS and to open it again, which ends the icon, and macOS takes the end of an
application whose question stands for a no."""

LOCK, NOTE = "icon.lock", "icon.json"
"""The files of the icon in the directory `front` of the state directory: the lock that it holds for
as long as it runs, and what it says of itself."""

SAID = "replies.json"
"""The file beside these two that stays when the icon ends: the pairing, the last `plan` of the
server that named tasks because a reply is ready, as its moment and their numbers, and those that no
notification has named yet (`waits`). An icon that starts later goes on from there. The server names
a reply once. So a number in the next plan is of another reply, such as one that the person asked
for because the first was too long, and is said again."""

JOB_MOST, JOB_ASKS = 40, 30
"""How much of the name of the job the title of such a notification has, and that of one about a
question. Windows takes 63 characters for a title, and the end of this one says what it is about."""

NOTIFICATIONS = {
    "allowed": "",
    "unasked": "",
    "asked": ("macOS asks whether JobOS may give notifications. The question stands at the top "
              "right of the screen, maybe between others, with the title \"JobOS\" Notifications. "
              "Put the mouse on it, choose Options, and then Allow. A click anywhere else on it "
              "counts as a no, and so does a question that nobody has answered once the icon "
              "ends."),
    "refused": ("macOS shows no notifications of JobOS, so its icon alone says when nothing is "
                "recorded. To change that, open System Settings, Notifications, JobOS, and switch "
                "on Allow notifications."),
}
"""What the person has to know in each state that the face of a Mac tells. macOS asks once for each
application. The question is a banner that shows its two answers only under the mouse. A click on
the banner itself puts it away, and macOS takes that for a no. Otherwise it stays for as long as the
application runs, and macOS never asks again after that."""

ASKS_SOON = ("Once JobOS has recorded for a minute or two, macOS asks at the top right of the "
             "screen whether JobOS may show notifications. Put the mouse on that question, choose "
             "Options, and then Allow. A click anywhere else on it counts as a no, and macOS does "
             "not ask again.")
"""What `on` says of a question that macOS has not asked yet. It comes `ASK_SECONDS` after the
recording has begun, and not at all while macOS keeps the screen from JobOS."""

NONE_HERE = "JobOS has no icon on this system yet."
THERE = "JobOS's icon is there, and starts at login from now on."
IS_FOR = ("JobOS's icon is {} now. It says whether JobOS records, and lets you pause it. It also "
          "tells you with a notification when nothing is recorded although you are at the "
          "computer.")
"""The same for somebody who has just set JobOS up and does not know of it (`is_for`). `on` puts in
where."""
WHERE = {"darwin": "in the menu bar", "linux": "in the panel"}
UNSEEN = ("JobOS tells you with a notification from now on when nothing is recorded although you "
          "are at the computer.")
"""In the place of either on a desktop that has no place for the icon."""
HIDDEN = ("Windows can hide new icons behind the arrow beside the clock. Drag JobOS's out of there "
          "to see it always.")
GONE = ("JobOS's icon is gone and does not come back at login. Nobody tells you now when the "
        "recording stops. `jobos client icon on` brings it back.")
NOT_THERE = ("does not run, so nobody tells you when the recording stops. `jobos client icon on` "
             "starts it.")
"""What is said of an icon that is missed, behind its name."""

log = logging.getLogger("jobos.icon")


class Item(NamedTuple):
    """A line of the menu. One without a key only says something, and one without a text is the line
    between two groups."""

    text: str
    key: str = ""
    items: tuple[Item, ...] = ()        # a menu below this one


class Shown(NamedTuple):
    """What the icon shows: its state, by which a face chooses the picture, and its menu."""

    state: str                          # recording, left_out, paused, cannot or stopped
    menu: tuple[Item, ...]


class Gone(Exception):
    """The face has ended."""


class NoFace(Exception):
    """This computer has no program that could be the face."""


class Face:
    """The program that shows the icon, at the other end of two pipes. What it prints to `errors`
    is printed by this program once it has ended."""

    def __init__(self, reads: int, writes: int, process: subprocess.Popen | None = None,
                 errors: BinaryIO | None = None) -> None:
        self.place: bool | None = None      # whether the desktop has one for an icon, once told
        self.notifications: str | None = None       # a key of `NOTIFICATIONS`, once told
        self._writes, self._process, self._errors = writes, process, errors
        self._refused = False
        self._token: str | None = None
        self._idle: float | None = None
        self._idle_at = 0.0
        # A thread reads, because Windows has no other way to wait for a pipe and for a time.
        self._told: queue.SimpleQueue[dict | None] = queue.SimpleQueue()
        self._reader = threading.Thread(target=self._read, args=(reads,), name="face", daemon=True)
        self._reader.start()

    def show(self, shown: Shown) -> None:
        self._write({"show": {"state": shown.state, "menu": shown.menu}})

    def say(self, title: str, text: str, keep: bool = False) -> None:
        """Have the system tell the person something, by a notification. Where it shows none at the
        time, the face keeps one that is still true later (`keep`), and refuses another one."""
        self._write({"say": {"title": title, "text": text, **({"keep": True} if keep else {})}})

    def ask(self) -> None:
        """Have macOS ask the person whether it may show JobOS's notifications."""
        self._write({"ask": True})

    def chosen(self, seconds: float) -> str | None:
        """The key of what the person chooses within so many seconds, None where that is nothing.
        What else the face tells meanwhile is kept. Raises `Gone` once the face has ended."""
        until = time.monotonic() + seconds
        while True:
            try:
                told = self._told.get(timeout=max(0.0, until - time.monotonic()))
            except queue.Empty:
                return None
            if told is None:
                raise Gone
            if "idle" in told:
                self._idle, self._idle_at = told["idle"], time.monotonic()
            if isinstance(told.get("place"), bool):
                self.place = told["place"]
            if isinstance(told.get("notifications"), str):
                self.notifications = told["notifications"]
            if told.get("said") is False:
                self._refused = True
            if isinstance(told.get("token"), str):
                self._token = told["token"]
            if isinstance(told.get("chosen"), str):
                return told["chosen"]

    def refused(self) -> bool:
        """Whether the face has told that a notification was not shown, since this was asked."""
        refused, self._refused = self._refused, False
        return refused

    def token(self) -> str | None:
        """What the desktop has given with the last click, None where it has given nothing. A window
        that is opened with it may come to the front. It serves once, so it is forgotten here."""
        token, self._token = self._token, None
        return token

    def idle(self) -> float | None:
        """The seconds since the last key or movement of the mouse. None where nobody tells them, or
        has not for a while."""
        known = isinstance(self._idle, (int, float))
        return self._idle if known and time.monotonic() - self._idle_at < IDLE_SECONDS else None

    def close(self) -> None:
        """End a face that this program has started. It does so by itself when its input ends."""
        if self._process is None:
            return
        self._process.stdin.close()
        try:
            self._process.wait(END_SECONDS)
        except subprocess.TimeoutExpired:
            self._process.kill()
            self._process.wait()
        self._reader.join(END_SECONDS)
        self._process.stdout.close()
        if self._errors is not None:
            self._errors.seek(0)
            print(self._errors.read().decode("utf-8", "replace"), end="", file=sys.stderr)
            self._errors.close()

    def _write(self, line: dict) -> None:
        left = json.dumps(line).encode("ascii") + b"\n"
        try:
            while left:
                left = left[os.write(self._writes, left):]
        except OSError:
            raise Gone from None

    def _read(self, reads: int) -> None:
        """Take the face's lines apart until it has ended. What is no object is passed over."""
        rest = b""
        while True:
            try:
                # Not through a file object: a thread that waits in one keeps Python from ending.
                got = os.read(reads, 65536)
            except OSError:
                got = b""
            if not got:
                self._told.put(None)
                return
            *lines, rest = (rest + got).split(b"\n")
            for line in lines:
                try:
                    told = json.loads(line)
                except ValueError:
                    continue
                if isinstance(told, dict):
                    self._told.put(told)


def _of_the_application() -> Face:
    """The helper application of a Mac, which has started this program."""
    if sys.stdin is None or sys.stdin.isatty():
        raise autostart.Unsupported("macOS shows the icons of applications alone. `jobos client "
                                    "icon on` starts the one that shows JobOS's.")
    writes = os.dup(1)
    os.dup2(2, 1)       # what this program prints goes into its log, and not to the application
    return Face(0, writes)


def _started(module: str) -> Face:
    """The face that this program starts, by the words that `command()` of its module gives."""
    words = importlib.import_module(f"jobos.client.{module}").command()
    if not words:
        raise NoFace("This computer has no program that can show JobOS's icon.")
    # Without a terminal this program writes into its log itself (`logfile`), and has no standard
    # error that its face could take over.
    errors = tempfile.TemporaryFile() if isinstance(sys.stderr, logfile.Log) else None
    process = subprocess.Popen(words, stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=errors)
    return Face(process.stdout.fileno(), process.stdin.fileno(), process, errors)


_FACES: dict[str, Callable[[], Face]] = {
    "darwin": _of_the_application,
    "linux": lambda: _started("icon_linux"),
    "win32": lambda: _started("icon_windows"),
}
"""How this program comes by its face, on each system that has one. On a system without a line here
there is no icon: nothing starts one, and no command and no sentence speaks of it (`has_face`). The
line of a face that this program starts is `lambda: _started("icon_of_that_system")`."""


def has_face() -> bool:
    """Whether JobOS has an icon on this system."""
    return autostart._system() in _FACES


def _menu(dirs: paths.Dirs, say: Callable[[str, str], None]):
    """What gives the state with its menu (`shown`) and does what was chosen in it (`choose`)."""
    from jobos.client import icon_menu      # which takes the types of the menu from this module

    return icon_menu.Menu(dirs, say)


class Icon:
    """What the process does for as long as its face is there."""

    def __init__(self, dirs: paths.Dirs, face: Face) -> None:
        from jobos.client.recorder import supervisor

        self.dirs, self.face = dirs, face
        self.menu = _menu(dirs, functools.partial(face.say, keep=True))     # what came of a click
        self.shown: Shown | None = None
        self.records: float | None = None   # since when it has shown that JobOS records
        self.asked = False
        self.opens = False          # whether the menu is about to be seen
        self.watch = watch.Watch(dirs, autostart._system())
        self.there = False                  # whether somebody was at the computer at the last look
        self.said: dict = {}                # as `SAID` has it, once it was read
        self.look_at = time.monotonic()
        self.faults: set[str] = set()       # where something has failed, by the lines of code
        self.me = {"pid": os.getpid(), "started": supervisor.process_start(os.getpid()),
                   "jobos": about.version()}
        self.noted: dict | None = None

    def step(self) -> None:
        """Show what has changed, say what there is to say, and wait a moment for a click. Raises
        `Gone` once the face has ended."""
        zone.read_anew()        # for the times that the menu and the watch name
        self.note()
        now = self.tried(self.menu.shown)
        if now is not None and (self.opens or now != self.shown):
            self.face.show(now)
            self.shown = now
        self.ask()
        if time.monotonic() >= self.look_at:
            self.look_at = time.monotonic() + watch.LOOK_SECONDS
            word = self.tried(self.look)
            if word is not None:
                self.face.say(*word)
            for says in (self.ready, self.counts):
                word = self.tried(says)
                if word is not None:
                    self.face.say(*word, keep=True)
        key = self.face.chosen(max(0.0, min(PASS_SECONDS, self.look_at - time.monotonic())))
        self.opens = key == "open"
        if self.face.refused():
            self.watch.take_back()
        if key is not None:
            # The opening of the menu starts nothing, and a click follows for which this may be.
            self.tried(self.menu.choose, key, None if self.opens else self.face.token())

    def ask(self) -> None:
        """Have macOS ask about the notifications, where it has not yet and JobOS has recorded for
        `ASK_SECONDS` without a stop."""
        if self.shown is None or self.shown.state not in ("recording", "left_out"):
            self.records = None
        elif self.records is None:
            self.records = time.monotonic()
        elif (self.face.notifications == "unasked" and not self.asked
                and time.monotonic() - self.records >= ASK_SECONDS):
            self.face.ask()
            self.asked = True

    def look(self) -> watch.Word | None:
        """What the watch has to say at this moment."""
        now = time.time()
        self.there = watch.at_the_computer(_locked(), self.face.idle(),
                                           watch.says_dark(self.dirs, now))
        return self.watch.look(now, self.there)

    def ready(self) -> watch.Word | None:
        """That replies have become ready, or that the agent which works the tasks asks something,
        by the numbers that the reader of the chats has kept of the server's last plan. Each is said
        once, and all replies that wait are said together, as are all questions after them: a
        notification that comes while nobody is at the computer is gone by the time they are back.
        The words name the job and the tasks and nobody else, because whoever looks at the screen
        sees them, also while the person shares it.

        On a Mac nothing is said before macOS shows the notifications of JobOS."""
        from jobos.client.reader import run as reader

        known = pairing.load(self.dirs)
        if known is None or (autostart._system() == "darwin"
                             and self.face.notifications != "allowed"):
            return None
        kept = _front(self.dirs) / SAID
        if self.said.get("client") != known.client:
            said = autostart._wrote(kept)
            whole = said.get("client") == known.client and all(
                isinstance(said.get(name), list) for name in ("plan", "waits"))
            self.said = said if whole else {"client": known.client, "plan": [], "waits": []}
        yours = reader.yours(self.dirs, time.time())
        plan = [yours.at, *yours.say, *yours.asks]
        new = yours if plan != self.said["plan"] else reader.Yours()
        asked = self.said.get("asks")
        waits = [*dict.fromkeys((*self.said["waits"], *new.say))]
        asks = [*dict.fromkeys((*(asked if isinstance(asked, list) else ()), *new.asks))]
        says = bool((waits or asks) and yours.count and self.there and _shows_words())
        left = ([], asks if waits else []) if says else (waits, asks)
        if new.say or new.asks or says:
            self.said = {"client": known.client, "plan": plan, "waits": left[0],
                         **({"asks": left[1]} if left[1] else {})}
            with contextlib.suppress(OSError):  # a full disk, on which it is said once all the same
                files.write_json(kept, self.said)
        return _word(str(known.job.get("slug")), waits, asks) if says else None

    def counts(self) -> tuple[str, str] | None:
        """That the list of what is left out counts no longer, or again, or that the desktop lets
        JobOS see fewer screens than there are now, by the report of the recorder that records now
        (`counted.notice`, `screens.notice`)."""
        from jobos.client import cli, describe
        from jobos.client.recorder import counted, screens

        status = autostart._wrote(pairing.recorder_dir(self.dirs) / "status.json")
        capture = describe._capture(status)[0]
        if not (self.there and capture.get("gate") == "recording"
                and describe.runs(status, time.time(), cli._held(self.dirs))):
            return None
        lets = describe.allowed(status)
        return (counted.notice(_front(self.dirs), capture.get("list"))
                or lets.asks and screens.notice(_front(self.dirs), *lets.screens) or None)

    def tried(self, does: Callable[..., Any], *words: str | None) -> Any:
        """What `does` returns, None where it fails. No fault in the watch or in the menu ends the
        process: another one would be started, whose watch counts from the beginning, so that nobody
        would ever say that nothing is recorded. The log has each fault once."""
        try:
            return does(*words)
        except Gone:        # by a word that the menu has the face say
            raise
        except Exception as error:
            where = "".join(traceback.format_tb(error.__traceback__))
            if where not in self.faults:
                self.faults.add(where)
                log.exception("something failed, and the icon goes on without it")
            return None

    def note(self) -> None:
        """Say in a file which process this is, of which JobOS, whether the desktop has a place for
        its icon, and how macOS stands on its notifications. A disk that is full does not end the
        process, which is there to say that nothing is recorded."""
        now = {**self.me, "place": self.face.place, "notifications": self.face.notifications}
        if now != self.noted:
            try:
                files.write_json(_front(self.dirs) / NOTE, now)
                self.noted = now
            except OSError:
                pass


def _locked() -> bool:
    """Whether nobody can be at the screen: it is locked, on a Mac also dark, or this login has
    none."""
    if autostart._system() == "darwin":
        from jobos.client.recorder import macos

        there, locked = macos.session_state()
    elif autostart._system() == "win32":
        from jobos.client.recorder import windows

        there, locked = windows.session_state()
    else:
        from jobos.client.recorder import linux

        there, _kind, locked = linux.local_session()
    return locked or not there


def _shows_words() -> bool:
    """Whether the system shows a notification at this moment, as far as it tells. Windows alone
    does: it shows none while a program fills the screen."""
    if autostart._system() != "win32":
        return True
    from jobos.client import icon_windows

    return icon_windows.shows_words()


def _word(job: str, waits: list[int], asks: list[int]) -> watch.Word:
    """The notification that these replies are ready, or where there is none, that the agent asks
    something about these tasks."""
    job, many = watch._short(job, JOB_MOST if waits else JOB_ASKS), len(waits or asks)
    if waits:
        title = f"{job}: a reply is ready" if many == 1 else f"{job}: {many} replies are ready"
    else:
        title = f"{job}: your agent asks you {'something' if many == 1 else f'{many} things'}"
    *others, last = watch._some(waits or asks)
    return watch.Word(title, f"Tasks {', '.join(others)} and {last}" if others else f"Task {last}")


def _front(dirs: paths.Dirs) -> Path:
    return dirs.state / "front"


def runs(dirs: paths.Dirs) -> bool:
    """Whether the icon of this copy of JobOS runs, by the lock that it holds. The system gives that
    up when the process ends, however it ends."""
    from jobos.client.recorder import supervisor

    return supervisor.claimed(_front(dirs), LOCK) is True


def told(dirs: paths.Dirs) -> dict:
    """What the icon has said of itself (`Icon.note`). One that was killed leaves it, so whether an
    icon runs is for `runs` to tell."""
    return autostart._wrote(_front(dirs) / NOTE)


def pid(dirs: paths.Dirs) -> int | None:
    """The number of the process of this copy's icon. None where none runs, and where the note is of
    another one: the system gives a number out again, so the process has to have started when the
    note says, too. Windows does not tell that."""
    from jobos.client.recorder import supervisor

    now = told(dirs)
    number = now.get("pid")
    if not isinstance(number, int) or number <= 1 or not runs(dirs):
        return None
    return number if supervisor.process_start(number) == now.get("started") else None


def stop(dirs: paths.Dirs) -> bool:
    """End the icon of this copy, whatever has started it, and return whether it is gone. On Windows
    no program can ask another one by a signal. There its face is asked, and the process ends with
    its face. Raises `OSError` where the system refuses the signal."""
    until = time.monotonic() + STOP_SECONDS
    signals = autostart._system() != "win32"
    if signals and (number := pid(dirs)) is not None:
        # Once: a second signal would break off what the first one has begun.
        os.kill(number, signal.SIGTERM)
    while runs(dirs):
        if time.monotonic() >= until:
            return False
        if not signals:
            from jobos.client import icon_windows

            icon_windows.request_stop()
        time.sleep(autostart.POLL_SECONDS)
    return True


# -- the commands ----------------------------------------------------------------------------

def add_parser(actions: argparse._SubParsersAction) -> None:
    """Register `jobos client icon on|off|status|run`."""
    parser = actions.add_parser(
        "icon", help="JobOS's icon, which also tells you when nothing is recorded")
    parser.add_argument("switch", choices=("on", "off", "status", "run"),
                        help="on: put the icon there, now and when you log in; off: take it away; "
                             "status: say which of the two holds; run: be the icon, as what "
                             "starts at login is")
    parser.set_defaults(run=_command)


def _command(args: argparse.Namespace) -> int:
    try:
        if not has_face():
            raise autostart.Unsupported(NONE_HERE)
        if args.switch == "run":
            return run()
        print({"on": on, "off": off, "status": status}[args.switch]())
    except (autostart.Unsupported, autostart.Failed) as error:
        print(f"jobos: {error}", file=sys.stderr)
        return 1
    return 0


def is_for() -> str:
    """What `on` is to say after the setup: `IS_FOR`, and on Windows where the icon is found."""
    return f"{IS_FOR} {HIDDEN}" if autostart._system() == "win32" else IS_FOR


def on(there: str = THERE) -> str:
    """Install the entry that starts the icon at login, and start an icon where none runs. Returns
    the sentences to print. Once it runs and comes back at each login they begin with `there`, or
    with `UNSEEN` where the desktop shows none. Raises `autostart.Unsupported` or
    `autostart.Failed`."""
    try:
        said = autostart.on("icon")
    except autostart.NotRunning as kept:
        raise autostart.Failed(f"{kept.installed} But {kept}") from None
    if not _stands():
        return said
    # An icon that was started a moment ago has not told yet what there is to know of it.
    system, until = autostart._system(), time.monotonic() + autostart.STARTED_SECONDS
    tells = {"darwin": "notifications", "linux": "place"}.get(system)
    while (now := told(paths.dirs())).get(tells) is None and tells and time.monotonic() < until:
        time.sleep(autostart.POLL_SECONDS)
    there = UNSEEN if now.get("place") is False else there.format(WHERE.get(system, "there"))
    known = ASKS_SOON if now.get("notifications") == "unasked" else _known(now)
    return f"{there}\n{known}" if known else there


def _known(now: dict) -> str:
    """What the person has to know of an icon that runs, by what it has said of itself: that the
    desktop has no place for it, or how macOS stands on its notifications. Empty for nothing, and
    behind a locked screen, for which GNOME ends its extensions, and with them the place that the
    icon has before and after."""
    if now.get("place") is False and _locked():
        return ""
    return _lacking(now.get("place")) or NOTIFICATIONS.get(now.get("notifications"), "")


def _lacking(place: bool | None) -> str:
    """What a Linux computer lacks for the icon (`icon_linux.missing`), empty on another system."""
    if autostart._system() != "linux":
        return ""
    from jobos.client import icon_linux

    return icon_linux.missing(place)


def amiss() -> str:
    """What `jobos client status` says of the icon: that none runs, that this computer lacks what
    shows it, or that macOS does not show its notifications. Empty where the person misses nothing,
    and on a system that has no icon."""
    if not has_face():
        return ""
    if runs(paths.dirs()):
        return _known(told(paths.dirs()))
    return _lacking(None) or f"The icon {NOT_THERE}"


def off() -> str:
    """End the icon that the entry has started and remove the entry. Returns the sentences to print.
    Raises as `on` does."""
    there = autostart._way("icon").exists()
    said = autostart.off("icon")
    if not there or runs(paths.dirs()):
        return said
    if autostart._system() == "win32":
        from jobos.client import icon_windows

        try:
            icon_windows.forget_name()
        except OSError as error:
            raise autostart.Failed(
                "The icon has ended and does not start at login any more. But the registry key "
                f"HKCU\\{icon_windows.name_key()} could not be removed: {error.strerror}") from None
    return GONE


def status() -> str:
    """Whether the icon runs and whether it starts at login, and what the person has to know of one
    that runs or lacks for one that does not, in sentences."""
    now = "The icon runs, and starts at login." if _stands() else autostart.status("icon")["detail"]
    known = _known(told(paths.dirs())) if runs(paths.dirs()) else _lacking(None)
    return f"{now}\n{known}" if known else now


def _stands() -> bool:
    """Whether the icon runs and comes back at the next login."""
    now = autostart.status("icon")
    return bool(now["installed"] and now["running"]
                and not autostart._switched_off(autostart._way("icon")))


def follow(switch: str) -> None:
    """Have the icon come or go with the recorder, whose entry `jobos client autostart` has switched
    `on` or `off`, and print what became of it. What keeps the icon away is printed as well and
    fails nothing: the recorder records without it."""
    if not has_face():
        return
    try:
        way = autostart._way("icon")
        if switch == "off" and way.exists():
            print(off())
        elif switch == "on" and not (_stands() and way.current()):
            print(on())
    except (autostart.Unsupported, autostart.Failed, OSError) as error:
        print(f"jobos: {error}", file=sys.stderr)


def run() -> int:
    """`jobos client icon run`: be the icon until the face has ended or the system says stop."""
    from jobos.client.recorder import AlreadyRunning, supervisor

    dirs = paths.prepare(paths.dirs())
    logfile.replace_missing(dirs.state / "icon.log")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(message)s")
    try:
        held = supervisor.claim(files.private_dir(_front(dirs)), LOCK)
    except AlreadyRunning:
        print("jobos: JobOS's icon runs already.", file=sys.stderr)
        return 1
    with held:
        for number in (signal.SIGTERM, signal.SIGINT):
            signal.signal(number, lambda *_: sys.exit(0))
        try:
            face = _FACES[autostart._system()]()
        except NoFace as none:
            # It ends well, or what has started it would start it again and again.
            print(f"jobos: {none}", file=sys.stderr)
            return 0
        try:
            icon = Icon(dirs, face)
            while True:
                icon.step()
        except Gone:
            print("jobos: the program that shows JobOS's icon has ended.", file=sys.stderr)
            return 1
        finally:
            face.close()
            files.remove(_front(dirs) / NOTE)
