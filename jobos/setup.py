"""`jobos setup`: the first run on a computer that is to be recorded.

One command takes a person from an installed JobOS to a computer that records: it says what
JobOS does here, asks where the recordings go, pairs this computer, starts the recorder and,
where the recordings stay on this computer, shows the first one as a picture of the screen. On a
computer that is paired already it starts the recorder where none runs, has the system asked again
that keeps the screen from it, asks what an earlier setup could not ask, names what is missing, and
offers an AI agent again where there is none.

The steps are methods of `Setup`, in the order in which `run` takes them. `Setup` is handed
everything it talks to: the terminal, what starts a role at login, the clock and the system's
name. The rest it does through the code of the commands a person would otherwise run by hand
(`jobos client join`, `jobos client allow`, `jobos hermes install`, `jobos connect`), so that the
setup and those commands cannot come to differ.
"""

from __future__ import annotations

import argparse
import contextlib
import importlib
import math
import os
import re
import shlex
import shutil
import sys
import time
import unicodedata
from pathlib import Path
from typing import Callable
from urllib.parse import urlsplit

from jobos import (about, connect, files, hermes, newer, own_ffmpeg, paths, programs, ring, rows,
                   words)
from jobos.client import cli as client_cli
from jobos.client import (banners_mac, describe, dialog, leave_out, pairing, plasma, private_mac,
                          told)
from jobos.client.api import Api, Refused, Stranger, Unreachable
from jobos.server import page, run, running, timeline
from jobos.server.archive import Archive
from jobos.server.store import Store, StoreError, bad_slug

USAGE = """jobos setup
       jobos setup --job NAME [--words] [--yes] [--no-autostart] [--no-wait]
       jobos setup --join "SERVER CODE" [--name NAME] [--yes] [--no-autostart]"""

SETUP = "jobos setup"
"""The command that goes on with a setup in which nothing could be recorded yet."""

WAIT_SECONDS = 60
"""How long a program that the system has just started may take to answer, and a recorder
that runs to record."""

BY_HAND_SECONDS = 300
"""How long the setup waits for a program that the person starts in another terminal."""

DELIVERY_SECONDS = 120
"""For how long after the end of a period the setup still waits for the recording that was
closed at that end. A recording is closed when its period of five minutes ends, and it
reaches the server within about a minute and a half of that: once the recorder has opened
its next file, or once the closed one has been still for a minute, the upload loop sends it
on its next look at the ring. Two minutes cover that with room to spare.

Where the short first film has not come, the setup names two ends and waits on, because a
recorder whose first picture comes after the first of them closes its first recording at the
second. The wait lasts until this long after the second, by the clock. Measured from its
beginning it would run out before that recording has arrived whenever it began early in a
period."""

SEEN = told.Thing("", "The person was shown their first recording.")
"""What is remembered (`told`) of whoever was shown it, so that no later setup offers it again. The
recordings cannot tell that alone: they can be gone by then, as after a long absence."""

ON_ITS_WAY_SECONDS = 30
"""For how long after its end the wait for the first recording says that one is on its way to
the server: the short first film, and after that the recording of a period. Then it counts
down to the next end of a period. The film needs three of these seconds as a rule. On Wayland
it can need more, because it goes on there until the screen changes."""

INTO_SECONDS = 5
"""How far into the first recording the person looks. Its sound begins a second or two after its
picture, and of a moment before that the page says that it was recorded without one."""

ASKED_EVERY_SECONDS = 10
"""How often the wait for the first recording asks the server whether it still answers. The wait
reads the server's records itself, and would not notice that the server has ended."""

WORDS_CHOICES = {
    ("screens", "calls"): "Both: about {} to fetch, {} on the disk.",
    ("screens",): "The words on the screens: about {} to fetch, {} on the disk.",
    ("calls",): "What is said in calls: about {} to fetch, {} on the disk."}
"""The answers to the question about the words, by what is fetched."""

WORDS_NOT_READ = "The words on the screens and in calls are not read."

WORDS_LEFT = ("jobos words install", "has the words on your screens and in calls read")
WORDS_HOW = ("jobos words", "says how the words on your screens and in calls can be read")
"""The command for them among those for afterward, where they are not read: the one that brings what
is missing, and where that cannot work, the one that names a line for the person."""

_HERMES = "hermes"
"""The word for Hermes Agent beside those of the agents that `jobos connect` knows."""

_ROLES = {"server": "the JobOS server", "client": "the recorder"}

def add_parser(commands: argparse._SubParsersAction) -> None:
    parser = commands.add_parser(
        "setup", usage=USAGE,
        help="set this computer up: pair it, start the recorder, see the first recording",
        description="Sets this computer up to be recorded. Without options it asks where the "
                    "recordings go and, if they stay on this computer, what the job is "
                    "called. The options answer these questions beforehand.")
    where = parser.add_mutually_exclusive_group()
    where.add_argument("--job", metavar="NAME",
                       help="keep the recordings on this computer, which is then the server "
                            "too, for the job of this name")
    where.add_argument("--join", metavar=("SERVER", "CODE"), nargs="+",
                       help="send the recordings to the server on another computer: the line "
                            "that `jobos server invite` printed there, or its address and "
                            "its code alone")
    parser.add_argument("--name",
                        help="the name to show for this computer on the server (default: "
                             "its own)")
    parser.add_argument("--words", action="store_true",
                        help="have the words on the screens and in calls read, and fetch what "
                             "reads them, as `jobos words install` does")
    parser.add_argument("--yes", action="store_true",
                        help="ask nothing, and take every offer as its default; the words are not "
                             "fetched without --words")
    parser.add_argument("--no-autostart", action="store_true",
                        help="install nothing that starts at login; the setup names the "
                             "commands to run in terminals instead")
    parser.add_argument("--no-wait", action="store_true",
                        help="do not wait for the first recording to arrive")
    parser.set_defaults(run=_run)


def _run(args: argparse.Namespace) -> int:
    first_run = Setup(Terminal(), Starter(), job=args.job,
                      join=" ".join(args.join) if args.join else None, name=args.name,
                      yes=args.yes, autostart=not args.no_autostart, wait=not args.no_wait,
                      words=args.words)
    try:
        status = first_run.run()
    except (KeyboardInterrupt, EOFError):
        # Ctrl-C, or the end of the input, at one of the questions.
        print()
        print("jobos: the setup was left before it was done. What it had done by then stays: "
              "`jobos client status` says how this computer stands, and `jobos setup` can be "
              "run again.", file=sys.stderr)
        status = 1
    except StoreError as error:
        # The server's records refuse to be read, as a file does that a newer JobOS wrote.
        # Whichever step opened them, the setup ends as the server's own commands do.
        print(f"jobos: {error}", file=sys.stderr)
        return 1
    # What ended it has named the command that goes on with it.
    first_run.where_to_type()
    return status


class Unsupported(Exception):
    """This system or this login has no way to start a role at login. The text is a sentence
    for the person."""


class Failed(Exception):
    """The system's own tool refused to start a role. The text says what it answered."""


class NotRunning(Exception):
    """The entry that starts a role at login is installed, and the role does not run.
    `installed` is the sentence about the entry. The text says what became of the role, as
    `jobos ROLE autostart on` prints it after `jobos: `. `started` is whether the role was
    started and did not run a moment later: it is False where the role's settings, or an
    ffmpeg that is missing, kept it from being started at all."""

    def __init__(self, installed: str, said: str, started: bool) -> None:
        super().__init__(said)
        self.installed, self.started = installed, started


class Starter:
    """What starts a role, `server` or `client`, now and at every login.

    The work is done by `jobos.autostart`. That module is loaded by its name at the moment a
    role is started, so that a module put in its place is the one that is asked.
    """

    def start(self, role: str) -> str:
        """Install and start `role`. Returns the sentences to print about it; raises
        `Unsupported` or `Failed` with the sentence to print instead, and `NotRunning`
        where the entry is installed and the role does not run. What macOS will ask is not
        among the sentences: the setup has it asked itself (`Setup.allow`)."""
        autostart = importlib.import_module("jobos.autostart")
        try:
            return autostart.on(role, asks=True)
        except autostart.Unsupported as error:
            raise Unsupported(str(error)) from None
        except autostart.Failed as error:
            raise Failed(str(error)) from None
        except autostart.NotRunning as kept:
            raise NotRunning(kept.installed, str(kept), kept.started) from None

    def icon(self) -> str:
        """Put JobOS's icon there, now and at every login. Returns what there is to say of it,
        with where macOS asks about its notifications, and nothing on a system that has no icon.
        Raises `Unsupported` or `Failed` as `start` does."""
        autostart = importlib.import_module("jobos.autostart")
        icon = importlib.import_module("jobos.client.icon")
        try:
            return icon.on(icon.is_for()) if icon.has_face() else ""
        except autostart.Unsupported as error:
            raise Unsupported(str(error)) from None
        except autostart.Failed as error:
            raise Failed(str(error)) from None

    def icon_shown(self) -> bool:
        """Whether the person sees JobOS's icon: it runs, and the desktop has a place for it."""
        icon = importlib.import_module("jobos.client.icon")
        dirs = paths.dirs()
        return icon.runs(dirs) and icon.told(dirs).get("place") is not False

    def installed(self, role: str) -> bool:
        """Whether the entry that starts `role` at login is installed. A system that cannot
        be asked reads as one without the entry."""
        return self._status(role, "installed")

    def starts_at_login(self, role: str) -> bool:
        """Whether that entry starts `role` at login: it is installed, and the person has not
        switched it off in the system's settings."""
        return self._status(role, "starts")

    def unheard(self, role: str) -> str:
        """What became of a role that its entry has started and that has written nothing of
        itself, as `jobos.autostart.unheard` says it."""
        return importlib.import_module("jobos.autostart").unheard(role)

    def _status(self, role: str, what: str) -> bool:
        autostart = importlib.import_module("jobos.autostart")
        try:
            return bool(autostart.status(role)[what])
        except (autostart.Unsupported, autostart.Failed, OSError):
            return False


class Terminal:
    """The person at the keyboard: what is said to them and what they answer."""

    def __init__(self) -> None:
        self._progress = 0      # the length of the progress line on the screen, if one is

    def interactive(self) -> bool:
        """Whether somebody can be asked: the input is a terminal."""
        return sys.stdin is not None and sys.stdin.isatty()

    def _rows(self, text: str) -> list[str]:
        """`text` as it is printed, row by row: in a terminal it is broken between words
        (`rows.broken`)."""
        if not sys.stdout.isatty():
            return [text]
        return rows.broken(text, shutil.get_terminal_size().columns - 1).split("\n")

    def say(self, text: str = "") -> None:
        """Print `text`, in a terminal broken between words (`_rows`). A progress line told of
        a wait that is over by now, so the text takes its row: blanks cover the row first, as
        far as a line may reach (`progress`), and with it what the terminal echoed of a
        Ctrl-C behind the line."""
        if self._progress:
            room = shutil.get_terminal_size().columns - 1
            sys.stdout.write("\r" + " " * room + "\r")
            self._progress = 0
        print("\n".join(self._rows(text)), flush=True)

    def progress(self, text: str) -> None:
        """Show `text` in place of the progress line before it. Only a terminal can replace a
        line; elsewhere a line for every second would fill a log, so none is written.

        The line is replaced by a carriage return, which takes the cursor to the start of
        the row it is in. A line that reaches the terminal's last column has wrapped into a
        second row, and the line after it would replace that row alone: every second would
        leave a row behind. One column less than the terminal has is therefore the most that
        is written: a longer text is cut there, and so are the blanks that cover the line
        before. An empty text removes the line, and the next one begins where it began.
        """
        if not sys.stdout.isatty():
            return
        room = shutil.get_terminal_size().columns - 1
        text = text[:room]
        sys.stdout.write("\r" + text.ljust(min(self._progress, room)) + ("" if text else "\r"))
        sys.stdout.flush()
        self._progress = len(text)

    @staticmethod
    def _forget_what_was_typed() -> None:
        """Drop what was typed before the question that comes now. It answers none: an Enter while
        the first recording is waited for would open the browser, and a second one would let an
        agent read the recordings."""
        if sys.stdin is None or not sys.stdin.isatty():
            return
        if os.name == "nt":
            import msvcrt

            while msvcrt.kbhit():
                msvcrt.getwch()
            return
        import termios

        with contextlib.suppress(OSError, ValueError, termios.error):
            termios.tcflush(sys.stdin, termios.TCIFLUSH)

    def choose(self, question: str, choices: list[str], default: int = 0) -> int:
        """Ask `question` and return the index of the choice that was taken. Enter takes the
        one at `default`."""
        self._forget_what_was_typed()
        self.say()
        self.say(question)
        for number, choice in enumerate(choices, 1):
            self.say(f"  {number}  {choice}")
        while True:
            answer = input(f"Your choice [{default + 1}]: ").strip()
            if not answer:
                return default
            if answer.isascii() and answer.isdigit() and 1 <= int(answer) <= len(choices):
                return int(answer) - 1
            self.say(f"Type a number from 1 to {len(choices)}, or press Enter for "
                     f"{default + 1}.")

    def line(self, question: str) -> str:
        """Ask `question` and return the line that is typed behind it, without the blanks
        around it."""
        self._forget_what_was_typed()
        self.say()
        *above, last = self._rows(question)
        for row in above:
            print(row, flush=True)
        return input(f"{last} ").strip()


def short_name(name: str) -> str:
    """The short name of a job that is called `name`, as the server's records take it:
    lower-case letters, digits and hyphens, 63 at most. "Acme Ltd" gives `acme-ltd`.

    A letter with a mark counts as the letter without it, every run of other characters
    becomes one hyphen, and none stands at either end. Empty when the name has no letter from
    a to z and no digit.
    """
    plain = unicodedata.normalize("NFKD", name.lower())
    plain = "".join(letter for letter in plain if not unicodedata.combining(letter))
    return re.sub("[^a-z0-9]+", "-", plain).strip("-")[:63].strip("-")


def _means(name: str, job: dict) -> bool:
    """Whether whoever types `name` means the job of a pairing: by its short name, by a name that
    gives it, or by the name that the job has on the server. That one need not give the short name,
    because `jobos server job add` is told both."""
    return short_name(name) == job.get("slug") or " ".join(name.split()) == job.get("name")


def pairing_line(text: str) -> tuple[str, str] | None:
    """The server's address and the pairing code in `text`: the line that `jobos server
    invite` prints, with the command in front or without it. None for anything else."""
    words = text.split()
    if words[:3] == ["jobos", "client", "join"]:
        words = words[3:]
    if len(words) != 2 or not words[0].startswith(("http://", "https://")):
        return None
    return words[0], words[1]


def records(status: object, now: float, held: bool | None = None,
            paused: bool = False) -> bool:
    """Whether the recorder that wrote `status` is writing the picture and the sound at the
    moment `now`. These are the conditions under which `describe.lines` says that it is
    recording: a recorder whose writers run and which has written no picture yet does not
    record so far. `held` is what the lock on the ring told about a running recorder, as
    `describe.runs` takes it. `paused` is whether recording is paused, which a recorder that
    records takes up within seconds."""
    return (not paused and describe.runs(status, now, held) and _gate(status) == "recording"
            and all((status.get(track) or {}).get("state") == "running"
                    for track in ("video", "audio"))
            and not describe.no_picture_yet(status))


def _gate(status: dict) -> str:
    """Why the recorder records or does not, in the word of its status file."""
    capture = status.get("capture")
    if isinstance(capture, dict):
        return str(capture.get("gate") or "recording")
    # Without a capture module the signal is the display, and empty while none answers.
    return "recording" if status.get("signal") else "no_session"


def _agent_name(word: str) -> str:
    """How a sentence names an AI agent."""
    return "Hermes Agent" if word == _HERMES else connect.AGENTS[word].name


def _shown(seconds: float, form: str) -> str:
    """A moment as this computer's clock shows it."""
    return time.strftime(form, time.localtime(seconds))


def _recorded_time(start: int, ended: int | None = None) -> str:
    """A time of day at which the recording that has a picture at `start` has one: the first whole
    minute from then on, or that second where it ends before one. `ended` is what the server
    knows of its end, and without that it is the end of its period."""
    minute = math.ceil(start / 60) * 60
    return (_shown(minute, "%H:%M") if minute < (ended or ring.period_end(start))
            else _shown(start, "%H:%M:%S"))


def _into(start: int, ended: int | None) -> int:
    """The moment at which the person looks at the recording that began at `start`
    (`INTO_SECONDS`), or its beginning where it does not last until then, or nobody knows."""
    return start + INTO_SECONDS if ended and start + INTO_SECONDS < ended else start


def _finds(name: str) -> bool:
    """Whether this terminal finds a program by its name."""
    return programs.which(name) is not None


def _browser_has_a_window(system: str) -> bool:
    """Whether a browser that is started here can open a window in front of the person. Without a
    display `webbrowser` takes one that is made of text, and that would take over the terminal in
    which the setup asks. Over SSH the window of a Mac or of Windows opens on a screen in front of
    which nobody may sit."""
    if system == "linux":
        return bool(os.environ.get("DISPLAY") or os.environ.get("WAYLAND_DISPLAY"))
    return not os.environ.get("SSH_CONNECTION")


def _first_film(left: float) -> str:
    """What the wait for the short first film says `left` seconds before its end, and after it."""
    return (f"The first recording is closed in {math.ceil(left)} s." if left > 0 else
            "The first recording is on its way to the server.")


def _waiting(now: float) -> str:
    """What the wait for the first recording says at the moment `now` where the short film has
    not come (`_first_film`), which is no more than the clock tells. A recording is closed at
    every end of a period. Whether this computer made one in a period is not known here before it
    has arrived, so nothing is said of the first recording: for half a minute after an end, that
    the recording of that period is on its way if there is one, and otherwise how long it is to
    the next end.

    The line is replaced every second, so it has to fit into one row of the terminal
    (`Terminal.progress`). Neither sentence is longer than 79 characters at any time of day,
    which is what a terminal of 80 columns shows in a row and replaces."""
    closes = ring.period_end(int(now))
    closed = closes - ring.PERIOD
    if now - closed < ON_ITS_WAY_SECONDS:
        return (f"If this computer closed a recording at {_shown(closed, '%H:%M')}, it is on "
                "its way to the server.")
    left = closes - int(now)
    return f"The next recording is closed in {left // 60} min {left % 60:02d} s."


class _Owner(Api):
    """The owner's side of the server's interface, as far as the setup asks. The owner is
    served on the server's own computer only, so the address is a loopback one. Every
    request carries the owner token, so what listens there has to show first that it holds that
    token (`Api`, with `own`)."""

    def add_job(self, slug: str, name: str) -> dict:
        return self._ask("POST", "/v1/owner/jobs", {"slug": slug, "name": name})["job"]

    def invite(self, slug: str) -> str:
        return str(self._ask("POST", "/v1/owner/invites", {"job": slug})["code"])


class Setup:
    """One first run. `run` takes the steps in order and returns the command's status: 0
    when this computer is paired at the end, also where the recorder does not record yet; 1
    when something kept it from being paired; 2 for options that cannot be followed. On a
    computer that was paired before, the status is the one that `paired` returns.

    `job` and `join` answer where the recordings go: on this computer for the job of that
    name, or with the server whose pairing line `join` holds. `terminal` asks and says,
    `starter` starts a role now and at every login, `clock` and `sleep` are the time, and
    `system` names the system as `sys.platform` does.
    """

    def __init__(self, terminal, starter, *, job: str | None = None, join: str | None = None,
                 name: str | None = None, yes: bool = False, autostart: bool = True,
                 wait: bool = True, words: bool = False,
                 clock: Callable[[], float] = time.time,
                 sleep: Callable[[float], None] = time.sleep, system: str = sys.platform):
        self.terminal, self.starter = terminal, starter
        self.job, self.join, self.name = job, join, name
        self.autostart, self.wait, self.wants_words = autostart, wait, words
        self.clock, self.sleep, self.system = clock, sleep, system
        # Without a terminal nobody can answer, and with --yes nobody is to be asked: an
        # offer is then taken as its default.
        self.asks = terminal.interactive() and not yes
        # The command that has macOS asked about the screen again. The next setup goes on from
        # there, but where nobody can be asked it asks nobody either.
        self.goes_on = SETUP if self.asks else client_cli.ALLOW
        self.started: dict[str, str] = {}   # role: "login", "hand" or "before"
        self.kept: set[str] = set()         # the roles whose entry is there and was not started
        self.slug = ""                      # the job's short name
        self.new_job: str | None = None     # its name, if the server does not have it yet
        self.words_work: Install | None = None     # fetches what reads the words
        self.words_left: tuple[str, str] | None = None      # the command for them, for the end
        self.first_picture = 0.0            # when the recorder was seen to have one
        # The moment of which a picture was shown, and the end of its recording, where it is known.
        self.shown: tuple[int, int | None] | None = None
        self.page_opened = False            # whether a browser was given the server's page
        self.readers: list[str] = []        # the agents that can look into the recordings now
        self.told_where = False             # whether the person knows where the commands work
        self.signed_in = True               # False where the setup knows that Hermes is not

    def run(self) -> int:
        self.began = self.clock()
        self.dirs = paths.dirs()
        # A computer that is paired already is not asked where its recordings go.
        if self.job is None and self.join is None and not self.asks \
                and pairing.load(self.dirs) is None:
            print(f"usage: {USAGE}", file=sys.stderr)
            print("jobos: the setup has to ask where the recordings go, and here nobody can "
                  "answer. Say it with --job NAME or with --join \"SERVER CODE\".",
                  file=sys.stderr)
            return 2
        remote = pairing_line(self.join) if self.join is not None else None
        if self.join is not None and remote is None:
            print("jobos: --join takes the line that `jobos server invite` printed on the "
                  "server, or its address and its code alone, as in --join "
                  "\"http://192.0.2.10:8760 K5K7-A72W-8KGN\".", file=sys.stderr)
            return 2
        if self.job is not None and not short_name(self.job):
            print(f"jobos: no short name can be made from the job's name {self.job!r}: it is "
                  "made of the letters a to z and of digits, and the name has none of them.",
                  file=sys.stderr)
            return 2
        if self.job is not None and not self.asks:
            # Nobody can be asked for another name, and the server, once it is started,
            # would refuse to add a job of this name. The rule is for a new job: a computer
            # can still be set up for one that the records hold under such a name already.
            slug = short_name(self.job)
            refused = bad_slug(slug)
            if refused and not any(job["slug"] == slug for job in self.jobs()):
                print(f"jobos: {refused}. Give the job another name with --job.",
                      file=sys.stderr)
                return 2

        paths.prepare(self.dirs)
        known = pairing.load(self.dirs)
        self.explain(known is None)
        if known is not None:
            status = self.paired(known)
            if self.wants_words:
                self.with_words(run.reaches_only_this_computer(known.server))
            return status
        if self.job is None and remote is None:
            remote = self.where()
        if not self.check():
            return 1
        local = remote is None
        if local:
            self.which_job()
            if not self.serve():
                return 1
        if not self.pair(remote):
            return 1
        self.extension()
        self.notifications()
        self.record()
        recording = self.recording()
        self.other_private_windows(recording)
        self.banners(recording)
        self.icon()
        self.with_words(local, recording)
        return 0

    # The steps

    def explain(self, first: bool = True) -> None:
        """Step 1: what JobOS does on this computer, and how to stop it. An update says of the
        windows and the screens only what was not said here (`told`). `first` says that this
        computer is not paired yet, so that every step follows."""
        found = told.now(self.dirs)
        if found.left_out and leave_out.lacks_extension(self.dirs):
            # A recorder that runs notes the windows for some seconds more once the extension went.
            found = found._replace(windows=[])
        self.terminal.say("JobOS records the screen of this computer and both sides of its "
                          "sound, while somebody is logged in and the screen is not locked. In a "
                          "call, that includes what the other people say.")
        for thing in (*found.windows, *found.screens):
            self.terminal.say(thing.text)
        self.terminal.say("The recordings are kept on a computer that you choose, and are sent "
                          "nowhere else.")
        self.terminal.say("To stop it later: `jobos client pause` stops the recording, and "
                          "`jobos client autostart off` keeps the recorder from starting at "
                          "login.")
        left_out = self.what_is_left_out(found.left_out, first)
        self.terminal.say()
        told.remember(self.dirs, (*found.windows, *found.screens, *left_out))

    def what_is_left_out(self, left_out: list[told.Thing],
                         first: bool = True) -> list[told.Thing]:
        """Whether password managers are left out here, by what there is to say of that. Returns
        what the person was told. Nothing is said where the recorder's settings cannot be read, for
        which the setup stops before it records.

        On a GNOME without the extension that the setup offers next it says so in its own words.
        With the extension comes the log of the windows as well, so the person hears of it before
        they are asked. On a computer that is set up already nothing is offered: there it names the
        command, in the words of the status."""
        if not left_out or not leave_out.lacks_extension(self.dirs):
            for thing in left_out:
                self.terminal.say(thing.text)
            return left_out
        if not first:
            from jobos.client.recorder import front, gnome_extension

            now = told.Thing(gnome_extension.SENTENCES["missing"], front.NO_WINDOWS)
            self.terminal.say(now.text)
            return [now]
        log = told.of_the_log(self.dirs)
        self.terminal.say(" ".join([
            "Password managers are recorded here like everything else, because GNOME tells no "
            "program which windows are open. JobOS brings a small extension of the desktop that "
            "changes this. It comes up before the first recording.",
            *(f"With it {thing.text}" for thing in log)]))
        return [*left_out, *log]

    def paired(self, known: pairing.Pairing) -> int:
        """Step 2, on a computer that is paired already. The pairing stays as it is. Where the
        recorder does not run, the steps that start one in a first run are taken, and no other. The
        same goes for the server where this computer has its own (`keeps_them`) and none answers.
        Where the recorder runs and its entry is switched off in the system's settings, the person
        is asked about the start at login, because nothing else shows it before the day on which
        nothing is recorded. An entry that is not there can be one that they have not wanted. So
        nobody is asked about it, and it is named with its command (`not_at_login`). Returns the
        command's status, which is 1 where one of the two does not run after that.

        Where it runs and the system keeps the screen from it, or macOS the microphone, that is said
        before the agents come, and the system is asked as in a first run (`kept_from_it`).

        Whoever named a server with --join, or another job with --job, wants this computer to
        record for that one. They are told how to end this pairing first, and no recorder is
        started for a pairing that they want to leave, nor the system asked for it: it would record
        the screen of the one job for the other.

        The first setup of this computer may have recorded nothing, after a no to the system's
        question or because the recorder did not start, and could not ask then what it asks once
        something is recorded. This one does, as soon as the recorder records (`left_open`,
        `first_look`).

        At its end it names what is missing on this computer, and says that there is
        nothing to set up only where that is nothing. One thing it offers instead of naming it: an
        AI agent where there is none (`missing_beside`)."""
        self.known, self.slug = known, known.job["slug"]
        self.terminal.say("This computer is already paired: what it records is for "
                          f"{client_cli._job(known)} and goes to {known.server}.")
        another = ("server" if self.join is not None else
                   "job" if self.job is not None and not _means(self.job, known.job) else "")
        if not another and self.keeps_them():
            self.url = known.server
            if not self.answers():
                self.terminal.say("The JobOS server of this computer does not answer. What is "
                                  "recorded waits until it does.")
                if not self.serve():
                    return 1
        if not another and not self.recorder_runs():
            self.terminal.say("The recorder does not run, and nothing is recorded until it does.")
            if not self.check():
                return 1
            self.extension()
            self.notifications()
            self.record()
            self.left_open(self.recording())
            self.icon()
            self.first_look()
            self.missing_beside()
            return 0 if self.recorder_runs() else 1
        more = ""
        if not another and self.autostart and self.starter.installed("client") \
                and not self.starter.starts_at_login("client"):
            more = " else"
            off = ("The recorder runs, but the next login does not start it: its entry is "
                   "switched off in the system's settings.")
            if self.asks:
                self.terminal.say(off)
                self.record()
                if not self.recorder_runs():
                    return 1
            else:
                # The person has switched it off, and a setup that asks nobody leaves it so.
                self.terminal.say(f"{off} `jobos client autostart on` switches it on, or says "
                                  "where you do that.")
        lacks = self.missing_needs()
        if lacks is None:
            return 1
        lacks = self.kept_from_it(self.asks and not another) or lacks
        if not another:
            lacks = self.left_open(self.look()[0]) or lacks
            self.first_look()
        lacks = self.missing_beside(not another) or lacks or leave_out.extension_is_off(self.dirs)
        if not another and self.autostart:
            lacks = self.not_at_login() or lacks
        other = another and (", and `jobos client leave` ends this pairing first where this "
                             f"computer is to record for another {another}")
        nothing = "" if lacks else f"There is nothing{more} to set up. "
        self.terminal.say(f"{nothing}`jobos client status` says what the recorder is doing{other}.")
        return 0

    def keeps_them(self) -> bool:
        """Whether the server that this computer is paired with is its own. Its address reaches only
        this computer, and the records here have the job. The server of another account has such an
        address too, and so has one elsewhere at the end of a tunnel."""
        return (run.reaches_only_this_computer(self.known.server)
                and any(job["slug"] == self.slug for job in self.jobs()))

    def not_at_login(self) -> bool:
        """Name what no entry starts at the next login, as on a computer that somebody has set up by
        hand, each with its command. Returns whether there was something."""
        roles = ["server", "client"] if self.keeps_them() else ["client"]
        roles = [role for role in roles if not self.starter.installed(role)]
        if not roles:
            return False
        names = " or ".join(f"the {'recorder' if role == 'client' else role}" for role in roles)
        ways = " and ".join(f"`jobos {role} autostart on`" for role in roles)
        self.terminal.say(f"The next login does not start {names}: JobOS has no entry for that. "
                          f"{ways} change{'s' if len(roles) == 1 else ''} it.")
        return True

    def kept_from_it(self, asks: bool) -> bool:
        """Whether the system keeps the screen from the recorder that runs, as after a no to its
        question, or macOS the microphone. What `jobos client status` says is said then. With
        `asks`, the system is asked as in a first run, and where it lets the recorder have the
        screen now, the recorder is waited for. Behind a lock nobody can answer macOS, and the
        status names the command for later. A desktop that does not answer the recorder has no
        question either."""
        status, mac = self.status(), self.system == "darwin"
        screen = _gate(status) == "consent_needed"
        locked = mac and _gate(status) == "locked" and status["capture"].get("consent") == "needed"
        voice = mac and describe.allowed(status).microphone != "granted"
        if not (screen or locked or voice):
            return False
        self.started["client"] = "login" if self.starter.installed("client") else "hand"
        asks = asks and not locked and not describe.portal_is_silent(status["capture"])
        # Nobody is told of the command that this setup runs for them in a moment.
        way = "" if asks else client_cli.MACOS_GOES_ON.format(client_cli.ALLOW) if mac else None
        for line in self.look(way)[1]:
            self.terminal.say(line)
        if asks and self.allow(known=True) and screen:
            self.recording(asked=True)
        return True

    def left_open(self, recording: bool) -> bool:
        """On a Mac that is paired already and records: what a first run asks behind step 8, of a
        person whom no setup has asked since JobOS records. Whoever has answered is not asked again,
        nor whoever was told where nobody could be asked. Returns whether there was anything to
        ask or to say."""
        if self.system != "darwin" or not recording:
            return False
        if "client" not in self.started:
            self.started["client"] = "login" if self.starter.installed("client") else "hand"
        asked = private_mac.is_open(self.dirs) and self.other_private_windows(recording)
        return self.banners(recording) or asked

    def first_look(self) -> None:
        """Step 10 on a computer that is paired already: where this setup has seen the recorder
        begin, and the server has no recording of this pairing from before, the first one is waited
        for and shown as in a first run, unless the person was shown one already. How they look at
        the recordings later is said behind it, which a first run has in its last lines.

        The server of this computer can be another account's, whose records are not here."""
        records_here = run.store_path(self.dirs)
        if not (self.first_picture and run.reaches_only_this_computer(self.known.server)
                and records_here.exists()) or told.knows(self.dirs, SEEN):
            return
        store = Store(records_here)
        try:
            before = store.segments(self.slug, end=int(self.began), track=ring.VIDEO)
        finally:
            store.close()
        if any(segment["client"] == self.known.client for segment in before):
            return
        self.url = self.known.server
        self.started["server"] = "before"
        self.first_recording()
        self.terminal.say("`jobos server page --open` shows the recordings of a day in your "
                          "browser.")
        self.the_icon_opens_it()

    def missing_needs(self) -> bool | None:
        """Name what the recorder needs and lacks on a computer that is set up, as `jobos client
        check` names it, with the line that installs it. Nobody is asked, but for the ffmpeg that
        JobOS fetches itself: no line brings that, and the check names this setup for it. A recorder
        that runs goes on with a program whose file is gone, and is not started anew here. Returns
        whether anything is missing, None where the recorder's settings cannot be read."""
        from jobos.client.recorder import needs, supervisor

        settings = supervisor.settings_path()
        try:
            cfg = supervisor.load_config(settings)
        except (OSError, ValueError) as error:
            print(f"jobos: cannot read {settings}: {error}", file=sys.stderr)
            return None
        found = needs.check(cfg, self.system)
        if needs.fetches(found):
            if not self.check():
                return None
            found = needs.check(supervisor.load_config(settings), self.system)
            return any(not need.found for need in found)
        gone = [need for need in found if not need.found]
        if not gone:
            return False
        for need in gone:
            self.terminal.say(need.line())
        self.terminal.say(needs.verdict(cfg, found)[0])
        if line := needs.one_line(found, self.system):
            for row in (needs.above(found, line, self.system), "", f"    {line}"):
                self.terminal.say(row)
        return True

    def missing_beside(self, offers: bool = True) -> bool:
        """Name what is missing beside the recorder on a computer that is set up, each with its
        command: what reads the words, unless this setup installs that, and an AI agent that has
        the recordings of the job. Both belong on the server's computer, and nothing is said of them
        on another one.

        Where there is no agent at all, the step of a first run is taken again (`agent`), which
        offers to install one. Its commands work only once there is one, and whoever left it for
        later comes back to the setup for it. Without `offers` they are named all the same: that is
        for a person who wants to leave this pairing. Returns whether anything was missing."""
        if not run.reaches_only_this_computer(self.known.server):
            return False
        settings = run.settings(self.dirs)
        found = words.stands(settings, self.dirs)
        lacks = [stand for stand in found if stand.ours and not stand.there]
        if self.wants_words:
            lacks = []
        for stand in lacks:
            self.terminal.say(stand.says)
        if lacks:
            kinds = tuple(stand.kind for stand in lacks)
            self.terminal.say(words.way(words.plan(settings, kinds, found)))
        if any(job == self.slug for job in (
                *(agent["job"] for agent in hermes.known_agents(self.dirs)),
                *(entry.job for entry in connect.entries(self.dirs)))):
            return bool(lacks)
        self.terminal.say(f"No AI agent looks into the recordings of {client_cli._job(self.known)} "
                          "yet.")
        here = [_HERMES] if hermes.program() else []
        here += [agent.word for agent in connect.able()]
        if here:
            self.agents_for_later(here)
        elif offers:
            self.agent(True)
        else:
            self.agents_to_get()
        return True

    def where(self) -> tuple[str, str] | None:
        """Step 3: where the recordings go. Returns the address and the pairing code of a
        server on another computer, or None when they stay on this one."""
        here = self.terminal.choose("Where are the recordings kept?", [
            "On this computer, which is then the server too.",
            "On a JobOS server on another computer."]) == 0
        if here:
            return None
        self.terminal.say("On that computer, `jobos server invite JOB` prints a line that "
                          "begins with `jobos client join`.")
        while True:
            found = pairing_line(self.terminal.line("Paste that line here:"))
            if found is not None:
                return found
            self.terminal.say("That is not the line: it holds the server's address and the "
                              "pairing code, as in `jobos client join http://192.0.2.10:8760 "
                              "K5K7-A72W-8KGN`.")

    def check(self) -> bool:
        """Step 4: what the recorder needs on this computer, as `jobos client check` lists
        it, without what is there. Where the system's package manager has what is missing, one line
        installs it, which is run in this terminal if the person says so, and never where nobody can
        be asked. Everything is looked at again after that. Where no line does, the person installs
        it and has it checked again, or goes on without. On a Windows without `winget` JobOS fetches
        ffmpeg itself, also where nobody can be asked: no password is needed for that, and Enter is
        a yes after each try that failed. Where only a value in the recorder's settings is missing,
        they are told where the settings are. What could not be looked into is
        shown too, and nothing is offered for it. The one thing that is built here, if the person
        wants it, is the helper application for macOS, as `jobos client helper build` builds it. On
        a Mac that has neither Homebrew nor the tools for that, it is asked about once the line has
        brought both.

        A line that did not end well leaves its last words in the terminal. Where all is as before,
        one sentence follows, and the question comes again without what stands above it.
        False when the recorder's settings cannot be read."""
        from jobos.client.recorder import macos_build, needs, supervisor

        settings = supervisor.settings_path()
        built = False       # whether the helper application was built in this step
        ran = False         # whether the line that installs what is missing was run in it
        failed = None       # what was missing when it last did not end well, and that line
        tried = False       # whether JobOS has tried in it to fetch ffmpeg itself
        choices = ["Yes.", "I have installed it: check again.", "Go on without it."]
        lacked = None       # the package manager that had to come first at the look before
        while True:
            try:
                cfg = supervisor.load_config(settings)
            except (OSError, ValueError) as error:
                print(f"jobos: cannot read {settings}: {error}", file=sys.stderr)
                return False
            found = needs.check(cfg, self.system)
            manager = needs.first(self.system)
            if lacked and not manager:
                ran = False     # It has come since, and no line of its own was run yet.
            lacked = manager
            line = needs.one_line(found, self.system, again=ran)
            again = failed == (found, line)
            said, missing = needs.verdict(cfg, found)
            if not again:
                for need in found:
                    if not (need.found and need.checked):
                        self.terminal.say(need.line())
                self.terminal.say(said)
            if not missing:
                return True
            # A build that ended well is not tried a second time: what it did not bring
            # then, it would not bring now. One that failed can be, once the person has
            # removed what kept it.
            if not (built or again) and any(need.what == needs.HELPER and not need.found
                                            and not need.waits for need in found):
                if self.offer("Build the helper application now?", ["Yes.", "No."]) == 0:
                    built = macos_build.build(None, self.system) == 0
                    if built:
                        continue
            if needs.fetches(found):
                if tried and not self.asks:
                    return True
                if not again:
                    self.terminal.say(own_ffmpeg.OFFER)
                answer = self.offer("Try it again?" if again else "Fetch it now?", choices)
                if answer == 2:
                    return True
                tried = tried or answer == 0
                failed = (found, line) if answer == 0 and not self.brings_ffmpeg(settings) else None
                continue
            if line:
                if not again:
                    for row in (needs.above(found, line, self.system), "", f"    {line}"):
                        self.terminal.say(row)
                if not self.asks:
                    return True
                # A line that was run and did not bring everything is not what Enter runs again.
                answer = self.terminal.choose(
                    f"Run it {'again' if again else 'now'}, in this terminal?", choices,
                    2 if ran else 0)
                if answer == 2:
                    return True
                ran = ran or answer == 0
                failed = (found, line) if answer == 0 and not self.installs(line) else None
                continue
            if all(need.found for need in found):
                # What the recorder lacks is a value in its settings, which nobody installs.
                question, choice = f"The recorder's settings are in {settings}.", "Check again."
            else:
                question = "JobOS installs nothing itself."
                choice = "I have installed it: check again."
            again = self.offer(f"{question} What now?", [choice, "Go on without it."], 1) == 0
            if not again:
                return True

    def brings_ffmpeg(self, settings: Path) -> bool:
        """Have JobOS fetch ffmpeg itself, and say where it is then, or why it was not fetched and
        how the person has one by hand, with the recorder's `settings`. Whether it was fetched."""
        try:
            place = own_ffmpeg.bring(self.terminal.progress, self.system)
        except own_ffmpeg.Failed as error:
            place, said = None, f"{error}. {own_ffmpeg.by_hand(settings)}"
        else:
            said = f"ffmpeg {own_ffmpeg.VERSION} is in {place}."
        finally:
            self.terminal.progress("")
        self.terminal.say(said)
        return place is not None

    def installs(self, line: str) -> bool:
        """Run the line that installs what is missing in this terminal, and say in one sentence
        where it did not end well. Whether it did. A line that begins with an installer is not run
        where that cannot be fetched (`needs.unfetched`)."""
        from jobos.client.recorder import needs

        manager = needs.first(self.system)
        if manager and manager.installer:
            self.terminal.progress(f"Asking for the installer of {manager.name}.")
            why = needs.unfetched(manager.installer)
            self.terminal.progress("")
            if why:
                self.terminal.say(f"{manager.name} was not installed, because its installer could "
                                  f"not be fetched: {why}.")
                return False
        if hermes.in_terminal(needs.command(line, self.system)) == 0:
            return True
        self.terminal.say(needs.broke_off(self.system))
        return False

    def which_job(self) -> None:
        """Step 5, the job: one that the server's records hold already, or a new one whose
        short name is made from what the person calls it. A name that the records would
        refuse for a new job (`bad_slug`) is asked for again here, where it is taken: the
        server is started after this step and would refuse the job only then."""
        known = self.jobs()
        name = self.job
        if name is None and known:
            choice = self.terminal.choose(
                "Which job is this computer recorded for?",
                [f"{job['name']} ({job['slug']})" for job in known] + ["A new job."])
            if choice < len(known):
                self.slug = known[choice]["slug"]
                return
        while True:
            if name is None:
                name = self.terminal.line(
                    "What is the job called? A job is a customer, an employer or a project "
                    "that should not mix with the others. Its name:")
            self.slug = short_name(name)
            if not self.slug:
                self.terminal.say("No short name can be made from that: it is made of the "
                                  "letters a to z and of digits, and the name has none of "
                                  "them.")
                name = None
                continue
            for job in known:
                if job["slug"] == self.slug:
                    self.terminal.say(f"There is a job with the short name {self.slug} "
                                      f"already ({job['name']}). This computer is recorded "
                                      "for it.")
                    return
            refused = bad_slug(self.slug)
            if refused is None:
                break
            self.terminal.say(f"{refused[0].upper()}{refused[1:]}.")
            name = None
        self.new_job = " ".join(name.split())
        self.terminal.say(f"The job's short name is {self.slug}.")

    def serve(self) -> bool:
        """Step 5, the server: make sure that one answers on this computer, started here or
        by the person. False when none does, and where another program answers in its place."""
        try:
            listen = run.settings(self.dirs).get("listen") or run.DEFAULT_LISTEN
            self.url = f"http://127.0.0.1:{run.parse_listen(listen)[1]}"
        except ValueError as error:
            print(f"jobos: {error}", file=sys.stderr)
            return False
        # What else answers there is asked first. A server that comes up between the two
        # questions, as at login, is found by the second and is no other program.
        other = self.other()
        if self.answers():
            self.started["server"] = "before"
            self.terminal.say(f"The JobOS server answers at {self.url}.")
            return True
        if other:
            print(f"jobos: {other}", file=sys.stderr)
            return False
        by_login = self.start("server")
        if "server" in self.kept:
            # Its entry is installed, and it was not started. Nothing is waited for, and
            # no command for a terminal is named: a server started there would be refused
            # as well.
            print("jobos: the setup cannot go on without the server. Run `jobos setup` again "
                  "once the file is corrected.", file=sys.stderr)
            return False
        if not by_login:
            self.by_hand("server")
        self.terminal.say(f"Waiting for the server to answer at {self.url}.")
        if self.wait_for(self.answers, WAIT_SECONDS if by_login else BY_HAND_SECONDS):
            return True
        if by_login:
            print(f"jobos: the server was started and does not answer at {self.url}. `jobos "
                  "server run` in a terminal shows what keeps it; then run `jobos setup` "
                  "again.", file=sys.stderr)
        else:
            print(f"jobos: no server answers at {self.url}. Start one with `jobos server "
                  "run`, leave it running, and run `jobos setup` again.", file=sys.stderr)
        return False

    def pair(self, remote: tuple[str, str] | None) -> bool:
        """Step 6: pair this computer, as `jobos client join` does. For a server on this
        computer the code is asked of it here and used at once, so nobody has to see it.

        The code is asked for as the owner. What answers at the server's address was started
        by the system or by the person, or ran before, and another program may listen there
        instead. So it first has to show that it holds the owner token, and is sent nothing
        where it does not."""
        if remote is None:
            token = run.owner_token(self.dirs)
            owner = _Owner(self.url, token, own=lambda: token)
            try:
                if self.new_job:
                    job = owner.add_job(self.slug, self.new_job)
                    self.terminal.say(f"Added the job {job['slug']} ({job['name']}).")
                remote = self.url, owner.invite(self.slug)
            except Stranger:
                print(f"jobos: {running.no_proof('127.0.0.1', urlsplit(self.url).port)}",
                      file=sys.stderr)
                return False
            except Unreachable as error:
                print(f"jobos: {error}", file=sys.stderr)
                return False
            except Refused as refused:
                print(f"jobos: the server at {self.url} refused: {refused}", file=sys.stderr)
                return False
            finally:
                owner.close()
            self.terminal.say(f"Pairing this computer for {self.new_job or self.slug}.")
        else:
            self.terminal.say(f"Pairing this computer with {remote[0]}.")
        joined = client_cli._join(argparse.Namespace(server=remote[0], code=remote[1],
                                                     name=self.name))
        if joined != 0:
            print("jobos: this computer is not paired, so nothing is recorded. `jobos setup` "
                  "tries again.", file=sys.stderr)
            return False
        self.known = pairing.load(self.dirs)
        self.slug = self.slug or str(self.known.job.get("slug", ""))
        return True

    def extension(self) -> None:
        """Before step 7, on a GNOME that tells its windows to no program: the extension that tells
        them to JobOS. It stands in front of the first recording, because it decides what is left
        out of the pictures. Where nobody can be asked it is installed, as what starts JobOS at the
        login is, because without it a password manager is recorded."""
        from jobos.client.recorder import gnome_extension

        try:
            if not leave_out.lacks_extension(self.dirs):
                return
        except ValueError:
            return
        self.terminal.say("GNOME tells no program which windows are open. JobOS brings a small "
                          "extension of the desktop that tells it to JobOS alone. It counts from "
                          "your next login on.")
        if self.offer("Install the extension?",
                      ["Yes.", "No. Password managers are recorded then."]) != 0:
            self.terminal.say("`jobos client leave-out extension on` installs it later.")
            return
        try:
            said = gnome_extension.SENTENCES.get(gnome_extension.install())
        except OSError as error:
            self.terminal.say(f"The extension is not installed. {error}. `jobos client leave-out "
                              "extension on` tries it again.")
            return
        self.terminal.say(said or "GNOME tells JobOS the open windows from now on.")
        self.terminal.say("`jobos client leave-out extension off` takes the extension away again.")

    def notifications(self) -> None:
        """Before step 7 as well, on a KDE Plasma whose rule hides notifications while the screen is
        shared: whether JobOS may switch it off. The desktop reads the rule when the share opens. It
        is the person's own setting, and nothing that is recorded hangs on it, so where nobody can
        be asked it is only said."""
        if not plasma.hides():
            return
        self.terminal.say(plasma.HIDDEN)
        if not self.asks:
            self.terminal.say(f"{plasma.COMMAND} ends that, and then {plasma.IN_A_CALL}. "
                              f"{plasma.ANEW}")
            return
        self.terminal.say(f"JobOS can switch that one rule off. Then {plasma.IN_A_CALL}.")
        if self.offer("Switch the rule off?",
                      ["Yes.", "No. The desktop shows no notifications while JobOS records."]) != 0:
            self.terminal.say(f"{plasma.COMMAND} does it later. {plasma.ANEW}")
            return
        try:
            plasma.switch_off(self.dirs)
        except OSError as error:
            self.terminal.say(f"The rule is still on. {error}. In the System Settings it stands "
                              "under Notifications, as \"During screen sharing\".")
            return
        self.terminal.say("The rule is off, and the desktop shows notifications while JobOS "
                          "records. `jobos uninstall` switches it on again.")

    def record(self) -> None:
        """Step 7: start the recorder, or say how the person starts it. Where it runs and
        its entry starts it at login, there is nothing to ask and nothing to start, and that
        is said. An entry that is switched off in the system's settings starts nothing, so the
        person is asked, and a yes switches it on where a program can do that."""
        if self.autostart and self.recorder_runs() and self.starter.starts_at_login("client"):
            self.started["client"] = "login"
            self.terminal.say("The recorder runs, and it starts at every login already.")
            return
        if self.start("client"):
            return
        if self.recorder_runs():
            self.started["client"] = "before"
            self.terminal.say("The recorder runs already.")
        else:
            self.by_hand("client")

    def recording(self, asked: bool = False) -> bool:
        """Steps 8 and 9: wait until the recorder records, and have the system asked on the
        way where it lets no program see the screen unasked, unless it was `asked` just now. Says
        what the recorder does, as `jobos client status` would. True when it records.

        Nothing is waited for once the person has not allowed the recording: the recorder
        waits for the person then. Where they have allowed it, the recorder has a minute
        from the answer on, and the seconds that are left of it are shown.

        A recorder that its settings or a missing ffmpeg kept from being started is neither
        waited for nor described. What keeps it has been said in the place of its start."""
        if "client" in self.kept:
            return False
        by_hand = self.started.get("client") == "hand"
        if not records(self.status(), self.clock(), self.held(), self.paused()):
            self.terminal.say("Waiting for the recorder to record.")
        if self.wait_for(self.recorder_runs, BY_HAND_SECONDS if by_hand else WAIT_SECONDS):
            self.ask_for_the_first_film()
            deadline = self.clock() + WAIT_SECONDS
            while True:
                status, now = self.status(), self.clock()
                if records(status, now, self.held(), self.paused()):
                    self.first_picture = now
                    break
                if not asked and _gate(status) == "consent_needed":
                    asked = True
                    if not self.allow():
                        break
                    # The person's time at the system's question is not the recorder's.
                    deadline = self.clock() + WAIT_SECONDS
                elif now >= deadline:
                    break
                else:
                    if asked:
                        self.terminal.progress("Waiting for the recorder to record, "
                                               f"{math.ceil(deadline - now)} s left.")
                    self.sleep(1)
        recording, lines = self.look("" if self.system == "darwin" else None)
        for line in lines:
            self.terminal.say(line)
        if not recording:
            self.terminal.say("`jobos client status` says later how it stands, and `jobos "
                              "client check` whether something that it needs is missing.")
        return recording

    def ask_for_the_first_film(self) -> None:
        """Have the recorder that runs now close its first film after twenty seconds, so that the
        person sees their screen from it soon (`first_recording`), or finds it on the page of a
        server on another computer. They pass while the setup says what the recorder does and asks
        about the words. A recorder whose settings cannot be read records nothing."""
        from jobos.client.recorder import supervisor

        with contextlib.suppress(OSError, ValueError):
            supervisor.ask_for_the_film(
                supervisor.load_config(supervisor.settings_path())["state_dir"], self.clock(),
                supervisor.SETUP)

    def first_ends(self) -> float:
        """When the recorder closes that film, which is counted from its first picture. Close to
        the end of a period it leaves it to that (`supervisor.Ring.close_on_request`)."""
        from jobos.client.recorder import supervisor

        ends = self.first_picture + supervisor.SHORTEST_SECONDS
        closes = ring.period_end(int(self.first_picture))
        return closes if closes - ends <= supervisor.NEAR_A_CUT_SECONDS else ends

    def other_private_windows(self, recording: bool) -> bool:
        """After step 8, on a Mac: whether JobOS leaves out the private windows of Chrome, Edge and
        Brave, which it asks the browsers about. macOS then has the person click once for each of
        them, and Enter is a yes. That Safari's are recorded is said, with the command that asks
        about them (`private_mac`). Where nobody is asked, or nothing is recorded yet, that command
        is named for all of them. Returns whether there was anything to say.

        A recorder that the person started in a terminal has the terminal's permissions, and nothing
        is said there."""
        return (self.system == "darwin" and self.started.get("client") != "hand"
                and private_mac.at_the_setup(self.dirs, self.terminal, self.asks and recording,
                                             recording))

    def banners(self, recording: bool) -> bool:
        """After step 9 as well, on a Mac: that macOS holds back the banners of the other programs
        while JobOS records, and where the person changes that. Whoever started the recorder,
        nothing is held back before it runs. Until macOS lets it record, the page of that
        permission is in front of the person, so nobody is asked to open another one. Returns
        whether there was anything to say."""
        return (self.system == "darwin" and self.recorder_runs()
                and banners_mac.at_the_setup(self.dirs, self.terminal, self.asks and recording,
                                             recording))

    def icon(self) -> None:
        """After step 9: JobOS's icon, which comes and goes with what starts the recorder at login.
        It comes now because macOS asks about its notifications a minute or two later, while the
        person is still there to answer. What keeps the icon away is said, and the setup goes on, as
        the recorder does without it."""
        if self.started.get("client") != "login":
            return
        try:
            said = self.starter.icon()
        except (Unsupported, Failed) as error:
            said = str(error)
        if said:
            self.terminal.say(said)

    def look(self, way: str | None = None) -> tuple[bool, list[str]]:
        """Whether this computer records at this moment, and what `jobos client status` would
        say of the recorder. Both come from one reading of the recorder's status, so that they
        cannot contradict each other.

        Where this setup has installed the entry that starts the recorder at login, that
        entry is how a recorder that does not run is started. The setup knows what it did,
        and does not ask the system for that. What became of a recorder that has written
        nothing of itself only the system knows.

        `way` is what is said of how the system comes to allow the screen: nothing where that was
        said just now or is done in a moment, and else the command that goes on, which is that of
        the status where it is None. A recorder in a terminal of a Mac has that terminal's
        permissions, and the status has the words for it."""
        status, now, held, paused = self.status(), self.clock(), self.held(), self.paused()
        entry = self.started.get("client") == "login"
        unheard = self.starter.unheard("client") if entry and not status else ""
        return (records(status, now, held, paused),
                describe.lines(status, now, self.system, entry=entry, held=held,
                               installed=about.version(), paused=paused, unheard=unheard,
                               way=None if self.system == "darwin" and not entry else way))

    def allow(self, known: bool = False) -> bool:
        """Step 8: say what the system is about to show, and have it asked as `jobos client
        allow` asks it. X11 and Windows ask nothing, and their recorder never says that it
        waits for this. Where the settings name the capture module of a package or none, or
        cannot be read, the command asks nothing and says why, and nothing is said before it.
        False where the recording is not allowed after this, which only the person can change.
        `known` says that the person has just read what macOS keeps from the recorder.

        macOS is asked about the helper application, which runs the recorder that starts at
        login. It does not tell of a Deny for the screen, so the person can end that wait with
        Ctrl-C, and the setup goes on.

        A recorder that the person started in a terminal has the terminal's permissions,
        and what the application may do is of no use to it. The program inside the application
        asks in the name of the terminal that it is run in, so that program is named then. The
        person has as long for it as for a program that they start by hand."""
        from jobos.client.recorder import macos, modules, supervisor

        try:
            cfg = supervisor.load_config(supervisor.settings_path())
        except (OSError, ValueError):
            cfg = None
        if cfg is None or cfg.get("capture") != modules.AUTO:
            return client_cli._allow(argparse.Namespace()) == 0
        if self.system == "darwin" and self.started.get("client") == "hand":
            app = macos.app_program(cfg)
            if os.path.exists(app):
                self.terminal.say("macOS has to be asked before a program may record the screen "
                                  "and the microphone. A recorder that runs in a terminal has "
                                  "that terminal's permissions. This line, typed into another "
                                  "window of that terminal, has macOS ask for both in the "
                                  "terminal's name. What you allow then holds for every "
                                  "program that is started in that terminal:")
                self.terminal.say()
                self.terminal.say(f"    {shlex.quote(app)}")
                self.terminal.say()
                return self.wait_for(lambda: _gate(self.status()) != "consent_needed",
                                     BY_HAND_SECONDS)
        if self.system == "darwin":
            # What macOS asks, and in whose name, is what the command says itself. A recorder that
            # records already lacks the microphone alone, and macOS may have had its answer.
            if not known and _gate(self.status()) == "consent_needed":
                self.terminal.say("macOS has to be asked before a program may record the screen "
                                  "and the microphone.")
        else:
            # The dialog covers the terminal, so the person reads this before it comes.
            self.terminal.say("The desktop has to be asked before a program may see the screen. It "
                              "opens its dialog for sharing the screen next, and remembers the "
                              f"answer. {dialog.before_it()}")
            if self.asks:
                self.terminal.line("Press Enter to see the dialog:")
        return client_cli._allow(argparse.Namespace(explained=True, then="the setup goes on",
                                                    again=self.goes_on)) == 0

    def with_words(self, local: bool, recording: bool | None = None) -> None:
        """The words, and around their install the steps after step 9: it goes on while they are
        taken. `recording` is whether this computer records. Without it no other step is taken, as
        on a computer that was paired before."""
        try:
            self.ask_for_words(local)
            if recording is not None:
                if recording and local:
                    self.first_recording()
                self.agent(local)
                self.summary(local)
                self.look_for_newer()
                self.what_to_ask()
            self.finish_words()
        finally:
            # A Ctrl-C at one of the questions, or an error: nothing goes on behind the person.
            if self.words_work is not None:
                self.words_work.stop()

    def ask_for_words(self, local: bool) -> None:
        """After step 9: whether the words on the screens and in calls shall be read, which needs
        what `jobos words install` brings. It is asked here because the computer fetches it while
        the setup goes on: the first recording is waited for next, and questions follow. Before
        the recorder ran it would have kept the first recording waiting.

        It is not asked where the server is another computer, because the words are read there, nor
        where nothing is missing, where the command could not install it, or where the disk has too
        little room for it. On a computer with little memory and no swap the question says what that
        means for the words."""
        if not local:
            self.terminal.say("The words on the screens and in calls are read on the server's "
                              "computer: `jobos words` says there whether they are.")
            return
        settings = run.settings(self.dirs)
        found = words.stands(settings, self.dirs)
        lacks = tuple(stand.kind for stand in found if stand.ours and not stand.there)
        if not lacks:
            return
        why, uv = words.not_here()
        self.words_left = WORDS_LEFT if why is None else WORDS_HOW
        if why is not None:
            return
        plans = {kinds: words.plan(settings, kinds, found)
                 for kinds in dict.fromkeys([lacks, *((kind,) for kind in lacks)])}
        why = words.not_now(plans[lacks], self.dirs, self.asks)
        if why is not None:
            self.terminal.say(f"{WORDS_NOT_READ} {why}")
            return
        wanted = lacks if self.wants_words else None
        if self.asks and not self.wants_words:
            offers, late = list(plans), words.comes_late(lacks)
            choice = self.terminal.choose(
                "JobOS can read the words on your screens and write down what is said in your "
                "calls, so that you and your agent find later what stood there and what was said. "
                "That is done on this computer alone. What it needs for that is fetched while the "
                f"setup goes on. {f'{late} Shall JobOS do that?' if late else 'Shall it?'}",
                [WORDS_CHOICES[kinds].format(*map(words.size, plans[kinds].megabytes()))
                 for kinds in offers] + ["Not now."])
            wanted = offers[choice] if choice < len(offers) else None
        if wanted is None:
            return
        why = words.bring_runtime(self.terminal)
        if why is not None:
            self.terminal.say(f"{WORDS_NOT_READ} {why}")
            return
        self.words_left = None
        if not self.asks or self.wants_words:
            self.terminal.say(f"Fetching what reads the words. {words.amounts(plans[wanted])}")
        self.words_work = words.Install(self.dirs, settings, plans[wanted], uv)
        self.words_work.begin(places=not words.in_a_window())

    def words_behind(self, row: str) -> str:
        """`row`, which the wait for the first recording shows, and behind it how far the words are
        where both fit into a row of a terminal of 80 columns."""
        said = "" if self.words_work is None else self.words_work.progress()
        both = f"{row} {said}"
        return both if said and len(both) < 80 else row

    def finish_words(self) -> None:
        """The last step: wait for the words where they are still being fetched, and say what came
        of it. On Windows it goes on in a window that waits for the end of this setup, which is why
        nothing comes after it. The server starts again there and knows no browser any more, so the
        window opens the page once more where this setup had opened it."""
        work = self.words_work
        if work is None:
            return
        if not work.done.is_set():
            self.terminal.say("What reads the words is still being fetched. Ctrl-C ends that, and "
                              "everything else stays as it is.")
        try:
            while not work.done.wait(0.2):
                self.terminal.progress(work.progress())
        except KeyboardInterrupt:
            work.stop()
            self.words_work = None
            self.terminal.say(f"{WORDS_NOT_READ} `jobos words install` begins again.")
            return
        self.words_work = None
        words.outcome(work, self.terminal, self.page_opened)

    def first_recording(self) -> None:
        """Step 10: wait for the first recording of this setup to reach the server, and show the
        screen a moment after its start (`_into`), or at its start where the film has a hole at that
        moment: on the page, where the person wants that, and otherwise as a picture, cut as
        `jobos server frame` cuts one.

        The first recording is one of this pairing that began after the setup did. The job
        may hold recordings of other computers, and what an earlier pairing for the same job
        left in this computer's ring is delivered under the new one: neither shows that this
        setup records.

        The recorder was asked to close its first film after twenty seconds
        (`ask_for_the_first_film`), which are counted down here from the first picture on
        (`_first_film`). Often they are over by now, and the film is there: then nothing is
        said of a wait. It has `ON_ITS_WAY_SECONDS` to arrive.

        Where it does not, as from a recorder of an older JobOS, on a slow computer or on a
        screen at rest in Wayland, the end of a period is waited for. The recorder may have
        begun its first recording before the next one or after it. So two ends are named before
        that wait, which lasts until a recording that was closed at the second of them has had
        the time to arrive (`DELIVERY_SECONDS`), and the sentence that ends a wait in which none
        arrived names that moment. The wait itself says what `_waiting` gives for the moment.
        How the waiting is ended is said once before it begins, in a line of its own: the line
        that is replaced every second has to fit into a row of the terminal.

        No recording arrives at a server that has ended. So the wait ends too once the server
        does not answer (`gone`)."""
        later = (f"Once a recording has arrived, `jobos server frame {self.slug}` saves a "
                 "picture of the screen as it was recorded.")
        short, minutes = "JobOS makes a short first recording now", ring.PERIOD // 60
        if not self.wait:
            self.terminal.say(f"{short}, and closes one every {minutes} minutes on the clock "
                              "after that.")
            self.terminal.say(later)
            return
        ends, closes = self.first_ends(), ring.period_end(int(self.clock()))
        second = closes + ring.PERIOD
        waits = ((f"{short}, to show you your screen as it is recorded.",
                  ends + ON_ITS_WAY_SECONDS, lambda now: _first_film(ends - now)),
                 (f"A recording is closed and delivered every {minutes} minutes on the clock. The "
                  f"first one arrives shortly after {_shown(closes, '%H:%M')} or after "
                  f"{_shown(second, '%H:%M')}.", second + DELIVERY_SECONDS, _waiting))
        store = Store(run.store_path(self.dirs))
        asked, how = self.clock(), "Ctrl-C ends the waiting, and the recorder goes on."

        def arrived() -> list[dict]:
            return [segment for segment in store.segments(self.slug, track=ring.VIDEO)
                    if segment["client"] == self.known.client and segment["start"] >= self.began]

        try:
            try:
                mine = arrived()
                for said, until, row in waits:
                    if mine or self.clock() >= until:
                        continue
                    self.terminal.say(said)
                    if how:
                        self.terminal.say(how)
                        how = ""
                    while not mine and self.clock() < until:
                        if self.clock() - asked >= ASKED_EVERY_SECONDS:
                            asked = self.clock()
                            if not self.answers():
                                self.gone()
                                return
                        self.terminal.progress(self.words_behind(row(self.clock())))
                        self.sleep(1)
                        mine = arrived()
            except KeyboardInterrupt:
                self.terminal.say("The waiting has ended. The recorder goes on recording.")
                self.terminal.say(later)
                return
            if not mine:
                self.terminal.say(
                    f"The first recording has not arrived by {_shown(until, '%H:%M')}. `jobos "
                    "client status` says what the recorder is doing, and "
                    f"`jobos server timeline {self.slug}` shows when a recording has arrived.")
                return
            start, ended = mine[0]["start"], mine[0]["ended"]
            ffmpeg = str(run.settings(self.dirs).get("ffmpeg") or "ffmpeg")
            for at in (_into(start, ended), start):
                try:
                    picture = timeline.frame(store, Archive(self.dirs.data), self.slug, at,
                                             [self.known.client], None, ffmpeg)
                    break
                except timeline.TimelineError as error:
                    if at == start or error.code != "no_picture":
                        self.terminal.say("The first recording has arrived, but no picture could "
                                          f"be cut from it: {error}.")
                        return
        finally:
            store.close()
        self.shown = at, ended
        told.remember(self.dirs, [SEEN])
        taken = f"This is your screen as it was recorded at {_shown(at, '%H:%M:%S')}"
        if self.looked_at(at, taken):
            return
        target = self.dirs.state / f"{self.slug}-{_shown(at, '%Y%m%dT%H%M%S')}.jpg"
        # A picture of the screen is recorded content: it is written for the account that
        # set this computer up, as `jobos server frame` writes one.
        files.write_atomic(target, picture, private=True)
        self.terminal.say(f"{taken}: {target}")

    def looked_at(self, at: int, taken: str) -> bool:
        """Offer to open the server's page in the person's browser, signed in, at the moment `at`,
        of which `taken` tells. Whether it was opened.

        A Ctrl-C is a no and does not end the setup: it can have been meant for the wait, which
        ended a moment ago, or for a browser that `webbrowser` waits for."""
        if not self.asks or not _browser_has_a_window(self.system):
            return False
        try:
            if self.terminal.choose(f"{taken}. Do you want to look at it in your browser?",
                                    ["Yes.", "No."]) != 0:
                return False
            _, opened = page.show(self.dirs, job=self.slug, view="timeline",
                                  client=self.known.client, at=at)
        except (KeyboardInterrupt, EOFError):
            print()     # below the question
            return False
        except (OSError, ValueError) as error:
            why = isinstance(error, OSError) and paths.refused(error) or error
            self.terminal.say(f"The page could not be opened: {why}.")
            return False
        if not opened:
            self.terminal.say("No browser could be started.")
            return False
        self.terminal.say("The page opens in your browser. If none appears, `jobos server page` "
                          "prints an address to open in one. The setup goes on here.")
        self.page_opened = True
        return True

    def gone(self) -> None:
        """Say that the server has ended while the first recording was waited for, and what
        starts it again. Of a server that ran before this setup, the system is asked whether
        an entry starts it."""
        by_login = (self.started["server"] == "login"
                    or self.started["server"] == "before" and self.starter.installed("server"))
        command = ("`jobos server autostart on`" if by_login else
                   "`jobos server run` in a terminal")
        self.terminal.say(f"The JobOS server does not answer at {self.url} any more, so the "
                          f"waiting has ended: {command} starts it again, and what is recorded "
                          "until then is kept on this computer.")

    def agent(self, local: bool) -> None:
        """Step 11: offer the recordings of the job to the AI agents of this computer, as `jobos
        hermes install` and `jobos connect` give them, and name these commands for the agents that
        do not get them now. What an agent reads goes to its provider, so none gets them without a
        yes. A Ctrl-C ends this step alone, because the computer is set up by now.

        The commands work beside the server only. Where the server is another computer, they are
        named for that computer and nothing is offered on this one."""
        if not local:
            self.terminal.say("An AI agent looks into the recordings on the server's computer, "
                              f"with `jobos hermes install {self.slug}` for Hermes Agent, and with "
                              f"`jobos connect {self.slug}` for another one.")
            return
        here = [_HERMES] if hermes.program() else []
        here += [agent.word for agent in connect.able()]
        try:
            if not here and self.hermes_installed():
                here, self.signed_in = [_HERMES], False
                self.signed_in = self.hermes_signed_in()
            for word in self.agents_wanted(here):
                if self.agent_reads(word):
                    self.readers.append(word)
        except (KeyboardInterrupt, EOFError):
            print()     # below the question
        if not here:
            self.agents_to_get()
        else:
            if not self.signed_in and not self.readers:     # what gives it the job says it too
                self.later("To sign it in to your plan later: jobos hermes sign-in")
            self.agents_for_later([word for word in here if word not in self.readers])
        # What gives Hermes the job asks whether it writes the records, or names this itself.
        if _HERMES not in self.readers:
            self.later("To have a Hermes agent also write the record of each meeting and of "
                       f"each day: {hermes.gives(self.dirs, self.slug)[-1]} --records on "
                       f"--evening {hermes.EVENING}")

    def hermes_installed(self) -> bool:
        """Where there is no agent, offer to install Hermes Agent with the line of its makers, which
        the person reads before they answer. Whether it is there after that. What the line needs
        comes first: a person copies the first line that stands there, and without `curl` that one
        of the makers fails in whatever terminal they put it. It is not offered where the disk would
        have too little room for the recordings then, which end where it is full."""
        if not self.asks:
            return False
        none = "JobOS answers questions through an AI agent, and it found none on this computer."
        app = hermes.takes_the_app(self.system)
        needed, free = hermes.TAKES["app" if app else ""], words._free(Path.home())
        takes = words.size(needed)
        if free is not None and free < needed + words.KEEP_FREE:
            self.terminal.say(f"{none} There is too little room to install Hermes Agent here: it "
                              f"takes about {takes}, {words.size(free)} are free on the disk of "
                              f"{Path.home()}, and {words.size(words.KEEP_FREE)} are to stay free "
                              "for the recordings.")
            return False
        said = (f"{none} Hermes Agent is one that is free and open source; it takes a ChatGPT, "
                "Claude or Grok plan, or a key of a provider.")
        does = f"runs this line of Hermes's makers for you ({hermes.GUIDE})"
        if app:
            said += (" Smart App Control is on here, and with it Windows refuses the Python that "
                     "Hermes's installer brings. The application of the same makers is signed, and "
                     "runs.")
            does = (f"installs it for you with this line ({hermes.GUIDE}), which fetches "
                    f"{words.size(hermes.APP_FETCHES)}")
        self.terminal.say(said)
        if not self.hermes_has_its_needs():
            return False
        line, command = hermes.installer(self.system)
        self.terminal.say(f"After a yes JobOS {does}. It takes from three minutes to half an hour, "
                          f"and about {takes} of the disk:")
        self.terminal.say()
        self.terminal.say(f"    {line}")
        if self.terminal.choose(f"Install Hermes Agent now ({takes})?", ["Yes.", "No."], 1) != 0:
            return False
        # The shell tells how `bash` ended, and that ends well where `curl` has brought it nothing.
        if hermes.in_terminal(command) == 0 and hermes.program():
            return True
        self.terminal.say("Hermes Agent is not installed: its installer did not end well, and what "
                          "it said last stands above.")
        return False

    def hermes_has_its_needs(self) -> bool:
        """Whether the installer of Hermes will find what it needs. A clean Debian has no Git, so
        the installer would end there right after its start. Where `apt` is there, the line that
        installs what is missing is run in this terminal, as for what the recorder needs (`check`).
        Elsewhere the person installs it. It is looked for again after either."""
        from jobos.client.recorder import needs

        ran = False         # whether the line was run
        while missing := hermes.lacking(self.system):
            line = hermes.what_brings(missing, self.system, again=ran)
            names = connect._in_a_row(missing, "and")
            are, them = ("is", "it") if len(missing) == 1 else ("are", "them")
            said = f"Hermes's installer needs {names}, which {are} missing here."
            choices = [f"{names} {are} installed now, go on.", "Not now."]
            runs = line.startswith("sudo ")
            if runs:
                said += f" Install {them} now with `{line}`? It asks for your password."
                choices.insert(0, "Yes.")
            elif line:
                said += (f" This line installs {them}. Copy it into another terminal:\n\n"
                         f"    {line}\n\nApple's dialog for that may open behind this window.")
            last = len(choices) - 1
            # A line that was run and did not bring everything is not what Enter runs again.
            answer = self.terminal.choose(said, choices, 0 if runs and not ran else last)
            if answer == last:
                return False
            if runs and answer == 0:
                ran = True
                if hermes.in_terminal(needs.command(line, self.system)) != 0:
                    self.terminal.say("The line did not end well, and what it said last stands "
                                      "above.")
        return True

    def hermes_signed_in(self) -> bool:
        """Offer to sign the new Hermes agent in to a plan. Whether it is signed in after that.

        `jobos hermes sign-in` runs as a program of its own. It starts others in a way that is safe
        only where no second thread runs, and here one can be fetching what reads the words."""
        if self.terminal.choose(
                "Hermes Agent is installed. Sign it in to your ChatGPT, Claude or Grok plan now? A "
                "key of a provider is set up with `hermes model` instead.",
                ["Yes.", "No."], 1) != 0:
            return False
        own = importlib.import_module("jobos.autostart").command("server")[:-2]     # no role
        return hermes.in_terminal([*own, "hermes", "sign-in"]) == 0

    def agents_to_get(self) -> None:
        """Name what gives an agent the recordings once one is there: Hermes, or one of those that
        `jobos connect` can serve on this system."""
        self.later(f"Once Hermes Agent is installed on this computer ({hermes.GUIDE}), this "
                   f"gives its agent the recordings of the job: {self.gives_hermes()}")
        others = connect._in_a_row([agent.name for agent in connect.AGENTS.values()
                                    if agent.file()], "or")
        self.later(f"This does it for {others}: jobos connect {self.slug}")

    def agents_wanted(self, here: list[str]) -> list[str]:
        """Those of the agents of this computer that the person lets look into the recordings."""
        if not self.asks or not here:
            return []
        names = connect._capital(connect._in_a_row([_agent_name(word) for word in here], "and"))
        job = client_cli._job(self.known)
        if len(here) == 1:
            question = (f"{names} is on this computer. Let it look into the recordings of {job}? "
                        "What it reads goes to its provider.")
            return here if self.terminal.choose(question, ["Yes.", "No."], 1) == 0 else []
        choice = self.terminal.choose(
            f"{names} are on this computer. Let them look into the recordings of {job}? What they "
            "read goes to their providers.", ["All of them.", "Choose.", "None."], 2)
        if choice != 1:
            return here if choice == 0 else []
        return [word for word in here if self.terminal.choose(
            f"Let {_agent_name(word)} look into the recordings?", ["Yes.", "No."], 1) == 0]

    def agent_reads(self, word: str) -> bool:
        """Give an agent the recordings of the job, by the code of the command that does it. What
        came of it is said there. Whether it has them."""
        if word == _HERMES:
            return hermes._install(argparse.Namespace(job=self.slug, profile=None)) == 0
        return connect.give(self.terminal, self.slug, connect.AGENTS[word]) == 0

    def gives_hermes(self) -> str:
        """What gives a Hermes agent the job. An agent works for one job, so for a second job on
        this computer that is an agent of its own, which another command makes first."""
        return hermes.in_a_row(hermes.gives(self.dirs, self.slug))

    def agents_for_later(self, left: list[str]) -> None:
        """Name the commands that give these agents the recordings later."""
        if _HERMES in left:
            self.later(f"To give a Hermes agent the recordings later: {self.gives_hermes()}")
        others = [word for word in left if word != _HERMES]
        if others:
            names = connect._in_a_row([_agent_name(word) for word in others], "or")
            # Without the word of an agent the command asks which one is meant.
            which = f" {others[0]}" if len(others) == 1 else ""
            self.later(f"To let {names} look into the recordings later: "
                       f"jobos connect {self.slug}{which}")

    def later(self, text: str) -> None:
        """Say what names commands for afterward, and in front of the first of them where they
        work."""
        self.where_to_type()
        self.terminal.say(text)

    def where_to_type(self) -> None:
        """Say once that `jobos` works in a new terminal, where this one does not find it by its
        name. That is so in the one in which the install line has just brought uv. The install said
        it before the setup began, which is a hundred lines further up by now. Where uv itself is
        found, its directory for tools is not on the PATH, and a new terminal finds them once uv
        has put it there."""
        if self.told_where or _finds("jobos"):
            return
        self.told_where = True
        first = "run `uv tool update-shell`, and " if _finds("uv") else ""
        self.terminal.say("This terminal does not find `jobos` by its name yet: "
                          f"{first}type these commands in a new one.")

    def summary(self, local: bool) -> None:
        """Step 12: whether this computer records now, what runs and what starts at login,
        and the commands for afterward.

        Whether it records is asked once more. The recording may have ended while the first
        one was waited for, and it may have begun since its minute was over."""
        slug = self.slug
        where = "this computer" if local else f"the server at {self.known.server}"
        job = client_cli._job(self.known)
        self.terminal.say()
        recording, lines = self.look(
            client_cli.MACOS_GOES_ON.format(self.goes_on) if self.system == "darwin" else None)
        if recording:
            self.terminal.say(f"This computer records for {job}, and the recordings are kept on "
                              f"{where}.")
        else:
            self.terminal.say(f"This computer is set up for {job} and is not recording now. What "
                              f"it records is kept on {where}.")
            for line in lines:
                self.terminal.say(line)
        runs = {"server": self.answers, "client": self.recorder_runs}
        for role, command in (("server", "jobos server run"), ("client", "jobos client run")):
            what = _ROLES[role]
            what = what[0].upper() + what[1:]
            how = self.started.get(role)
            # Of an entry that is switched off in the system's settings, `on` has said that.
            if how == "login" and self.starter.starts_at_login(role):
                self.terminal.say(f"{what} starts at every login.")
            elif how == "hand":
                self.terminal.say(f"{what} runs for as long as `{command}` runs in its "
                                  "terminal. Nothing starts it at login.")
            elif how == "before" and runs[role]():
                self.terminal.say(f"{what} ran already, and this setup did not change how it "
                                  "is started.")
        self.later("What you may need afterward:")
        commands = [("jobos client status", "says what the recorder is doing"),
                    ("jobos client pause", "stops the recording until `jobos client resume`")]
        if local:
            commands += [(f"jobos server invite {slug}", "adds another computer to this server"),
                         (f"jobos server timeline {slug}", "shows when the job was recorded"),
                         ("jobos server page --open",
                          "shows the recordings of a day in your browser")]
        if self.words_left:
            commands.append(self.words_left)
        width = max(len(command) for command, _ in commands)
        for command, use in commands:
            self.terminal.say(f"  {command:{width}}  {use}")
        if local:
            self.the_icon_opens_it()
        else:
            self.terminal.say(f"On the server, `jobos server timeline {slug}` shows when the "
                              "job was recorded, and `jobos server page` shows the recordings "
                              "of a day in a browser.")

    def the_icon_opens_it(self) -> None:
        """Say that the server's page opens from JobOS's icon too, where the person sees one."""
        if self.starter.icon_shown():
            self.terminal.say("The page opens from JobOS's icon as well: click on it and choose "
                              "\"Open the page of today\".")

    def look_for_newer(self) -> None:
        """Step 13: whether JobOS shall look for a newer one, which is asked once. It comes last,
        because nobody needs it to begin. Where nobody is asked it is not switched on, unlike the
        offers before it: the look asks somebody else's server. The command that switches it on is
        named then."""
        if self.asks:
            newer.ask(self.dirs, self.terminal)
        elif newer.unsaid(self.dirs):
            self.terminal.say(newer.OFF)

    def what_to_ask(self) -> None:
        """The last lines: what the person can ask now, where an agent has the recordings. What has
        to be there first is said. The time in the last question is one that has been recorded, and
        before the first recording has arrived there is none."""
        if not self.readers:
            return
        first = [] if self.shown is not None else ["a recording has arrived"]
        if not self.signed_in:
            first.append("Hermes Agent is signed in (`jobos hermes sign-in`)")
        when = f"Once {' and '.join(first)}," if first else "Now"
        questions = ["What did I do in the last hour?", "What was said in my last call?"]
        if self.shown is not None:
            questions.append(f"What stood on my screen at {_recorded_time(*self.shown)}?")
        self.terminal.say()
        self.terminal.say(f"{when} you can ask {self.where_to_ask()}, for example:")
        for question in questions:
            self.terminal.say(f"  {question}")

    def where_to_ask(self) -> str:
        """Where a question about the recordings is asked, as a part of a sentence. The server's
        page hands one to Hermes alone."""
        agents = [_agent_name(word) + (" (`hermes` in a new terminal)" if word == _HERMES else "")
                  for word in self.readers]
        chats = f"in a new chat of {connect._in_a_row(agents, 'or')}"
        if _HERMES not in self.readers:
            return chats
        return f"on JobOS's page, in its view Ask (`jobos server page --open`), or {chats}"

    # What the steps share

    def offer(self, question: str, choices: list[str], default: int = 0) -> int:
        """The person's choice, or `default` where nobody is asked."""
        return self.terminal.choose(question, choices, default) if self.asks else default

    def start(self, role: str) -> bool:
        """Start `role` now and at every login, where the person wants that and the system
        has a way. True when the entry that starts it is installed; where the system could
        not install it, its sentence is said.

        A role that does not run after this has its entry all the same, and the answer is
        True. What became of it is said as `jobos ROLE autostart on` says it. One that its
        settings or a missing ffmpeg kept from being started is noted in `kept`. One that was
        started is waited for as after every start: it may take longer to say that it runs than
        it was looked for, and on two of the three systems a role that failed is started
        again."""
        what = _ROLES[role]
        wanted = self.autostart and self.offer(
            f"Start {what} now and at every login?",
            ["Yes.", f"No: I start it myself, with `jobos {role} run` in a terminal."]) == 0
        if not wanted:
            return False
        if not self.asks:
            self.terminal.say(f"Starting {what}, now and at every login.")
        try:
            self.terminal.say(self.starter.start(role))
        except NotRunning as kept:
            self.terminal.say(kept.installed)
            print(f"jobos: {kept}", file=sys.stderr)
            if not kept.started:
                self.kept.add(role)
        except (Unsupported, Failed) as error:
            self.terminal.say(str(error))
            return False
        self.started[role] = "login"
        return True

    def by_hand(self, role: str) -> None:
        """Name the command that runs `role` in a terminal, for the person to start."""
        self.started[role] = "hand"
        self.terminal.say(f"Start {_ROLES[role]} in another terminal and leave it running:")
        self.terminal.say()
        self.terminal.say(f"    jobos {role} run")
        self.terminal.say()

    def wait_for(self, happened: Callable[[], bool], seconds: float) -> bool:
        """Wait until `happened()` is true, for `seconds` at most. Whether it came true."""
        deadline = self.clock() + seconds
        while not happened():
            if self.clock() >= deadline:
                return False
            self.sleep(1)
        return True

    def answers(self) -> bool:
        """Whether the JobOS server of this installation answers on this computer. It alone
        can show that it holds the owner token. Another program may listen at the address,
        and answer as a JobOS server does when it is asked whether one runs."""
        return running.holds_token("127.0.0.1", urlsplit(self.url).port,
                                   run.owner_token(self.dirs))

    def other(self) -> str:
        """What there is to say of a program that answers at the server's address and does
        not turn out to be the server (`answers`). Empty where nothing answers there.

        One that answers as a JobOS server does may be one: this installation's, from before
        an upgrade, or another account's. What ends such a server is said of it as everywhere
        (`running.no_proof`)."""
        port = urlsplit(self.url).port
        api = Api(self.url, timeout=running.ANSWER_SECONDS)
        try:
            jobos_like = bool(api.health().get("ok"))
        except Refused:
            jobos_like = False
        except Unreachable as error:
            # Where the request failed, the cause says how. A program has the port that closes
            # the connection or answers without HTTP. Nothing listens at a port that refuses
            # the connection, and a listener that is only slow may be the server.
            cause = error.__cause__
            if isinstance(cause, OSError) and (isinstance(cause, ConnectionRefusedError)
                                               or not isinstance(cause, ConnectionError)):
                return ""
            jobos_like = False
        finally:
            api.close()
        elsewhere = (f"with the setting listen in {self.dirs.config / 'server.json'}, as in "
                     "{\"listen\": \"127.0.0.1:8770\"}, and run `jobos setup` again.")
        if jobos_like:
            return (f"{running.no_proof('127.0.0.1', port)} Where another program has the port, "
                    f"give the server another one {elsewhere}")
        return (f"another program answers at 127.0.0.1:{port}, where the JobOS server would. End "
                f"that program, or give the server another port {elsewhere}")

    def jobs(self) -> list[dict]:
        """The jobs in the server's records of this computer. They are read as the managing
        commands read them, without a running server; no records are made where none are."""
        path = run.store_path(self.dirs)
        if not path.exists():
            return []
        store = Store(path)
        try:
            return store.jobs()
        finally:
            store.close()

    def status(self) -> dict:
        """What the recorder's status file says; nothing when it is missing or half written."""
        try:
            found = files.read_json(pairing.recorder_dir(self.dirs) / "status.json")
        except (OSError, ValueError):
            return {}
        return found if isinstance(found, dict) else {}

    def held(self) -> bool | None:
        """What the lock on the ring tells about a running recorder, as `jobos client
        status` asks it; None where it does not tell."""
        return client_cli._held(self.dirs)

    def paused(self) -> bool:
        """Whether recording is paused, by the person or by a share that the person ended."""
        return pairing.is_paused(self.dirs)

    def recorder_runs(self) -> bool:
        return describe.runs(self.status(), self.clock(), self.held())
