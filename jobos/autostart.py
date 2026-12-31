"""Starting the server and the recorder when the person logs in.

`jobos server autostart on|off|status` and `jobos client autostart on|off|status` install,
remove and describe an entry of the system's own way of starting a program for one account:

    Linux    a systemd user unit, `jobos-server.service` or `jobos-client.service`
    macOS    a launchd agent, `tech.jobos.server` or `tech.jobos.client`
    Windows  a value of the account's `Run` key, `JobOS server` or `JobOS client`

JobOS's icon is a third role with an entry of the same kind, whose name ends in `icon`. It has the
commands `jobos client icon on|off|status`, and its entry comes and goes with the recorder's
(`jobos.client.icon`). `on` never ends an icon that runs, not even to start it with a new command:
`on` can have been started from the menu of that icon, and would end with it.

The entry runs a role as `PYTHON -P -m jobos ROLE run`, with the Python that runs this
installation, so that nothing depends on a `jobos` command being found by the session that
starts the entry. In a systemd unit `env` stands before the Python (`_Systemd.words`).
Everything is the account's own: nothing here asks for elevated rights or writes outside the
account's directories.

The three ways differ in what they do about a role that has ended. systemd and launchd start it
again after a failure, and not after it ended well, so the commands that stop a role still end
it. Windows starts a role at login and at no other time.

systemd starts the recorder again ten seconds after a failure, every time. The server's unit has
systemd wait longer after each failure, from ten seconds up to five minutes (`RestartSteps=`
and `RestartMaxDelaySec=`): a server that cannot start as it is set up, with a wrong value in
its settings or with its address taken by another server, fails at every start, and would be
started every ten seconds for as long as the person is logged in. Once the cause is corrected,
the next start brings the server back, at most five minutes later. systemd knows the two keys
since version 254; an older one passes over them and keeps the ten seconds. The recorder's unit
has neither key: a recorder that failed has to come back at once, and systemd counts the
failures until the unit is stopped, so a wait that has grown would stay long for the rest of a
login.

Every role has programs of its own at work: the server one that reads the screens and one that
writes down what is said in calls, the recorder its encoders, and the icon the browser that a click
has started. Where the memory of the computer runs out, Linux can end one of them. systemd then
stops the whole unit by itself, and the units have it go on (`OOMPolicy=`): the server and the
recorder start such a program again. systemd knows the key since version 243, and an older one
passes over it.

One end of the recorder is no failure that passes: it refuses settings with which it cannot
record, and would refuse them at every start. It has a status of its own for that, which its unit
names (`RestartPreventExitStatus=`), so systemd leaves it ended. Once the settings are corrected,
`on` starts it, and so does the next login. An account that lingers keeps its service manager
through a logout, so there it is `on` or the next start of the computer.

launchd has no such keys: its pause between two starts is always the same, whatever the status.
Windows starts nothing again.

A second, separate copy of JobOS on the account, which `JOBOS_HOME` sets apart, has entries of
its own. Their names carry eight hexadecimal digits of the SHA-256 of that directory, and they
pass the directory on with `--home`, so neither copy's `off` touches the other's entry.

Whether a role runs is read from what the role writes about itself and not from the entry,
because a person may have started it by hand in a terminal. The recorder is asked for of the
lock that it holds on its ring, which is given up at once when the recorder is ended from
outside. Where the lock does not tell, as for a recorder of an older JobOS, the recorder's
status file does. `on` starts no second copy of a role that runs by hand: it installs the entry,
which takes over at the next login. `off` ends what the entry started and leaves alone what a
person started.

A role that does not run is started by `on`, whatever systemd says of its unit. systemd calls a
unit active from the start of its process until that process has ended, and a role answers for a
shorter time than that. So a role that is still ending is started once it has ended, and one that
was started a moment ago and does not say yet that it runs is started anew.

`on` does not say that a role was started which cannot start. Before it starts one, it reads
the role's settings as the role's program reads them when it starts. Where the program would
refuse them, the entry is installed all the same, nothing is started, and `on` says the
program's own sentence in the place of the start. After a start it looks for the role for up
to five seconds, as `status` looks. Where the role does not run by then, the system that
started it is asked for its process. A role whose process has ended is said to have ended
right after its start, with where what it printed can be read: the journal for a systemd
unit, and on the other systems the log file that the entry gives the role. One whose process
is alive is slower than that, which is no failure: `on` says that it has not come up yet, and
says the same where the system does not tell.

An entry has to work whichever shell `on` was run in. A role looks for ffmpeg on the `PATH` it
is started with, unless its settings name one by its path. A systemd unit has the `PATH` of the
account's service manager and nothing of the shell's. So `on` asks the manager for it and looks
there (`login_path`). Where the recorder would find no ffmpeg, its unit is installed, nothing is
started, and `on` says what the shell finds and what to install. The server is started without
one: it looks for ffmpeg whenever it needs it.

A launchd agent has a short `PATH` of its own, so its file names the directory in which the shell
of `on` finds ffmpeg or, where that shell finds none, the directory that the installed agent
names, as long as an ffmpeg is in it, or else that of Homebrew. On Windows a role has the account's
`PATH` after a login, and the shell's where `on` starts it. Where the role would lack ffmpeg because
the shell does, `on` changes nothing and says so. An ffmpeg that a Hermes agent has brought for
itself counts on no system (`programs.find`).

On a Mac a person can switch off under Login Items in System Settings what launchd starts. macOS
then ends the program and does not start it at the next login, and leaves the agent's file as it
is. `status` and `on` therefore ask macOS, through the helper application where it is there, and
say that the entry is switched off in the place of saying that it starts the role.

On Windows a person does the same under Apps, Startup in its settings, or in its Task Manager.
Windows leaves the value in the `Run` key as it is, runs it no more, and notes the switch in a value
of the same name under a key of its own. `status` reads that one. `on` is the person's newer word:
it deletes what Windows has noted, which switches the entry on again, and says so, where on a Mac it
says where the person does that. `refresh` leaves the switch as the person set it, and `off` deletes
it with the entry.

Other code calls `on`, `off`, `refresh`, `status` and `unheard`. The first three raise
`Unsupported` or `Failed` when they cannot do what was asked, and `on` raises `NotRunning` where it
has installed the entry and the role does not run. `refresh` gives an entry the text that this
JobOS writes, and changes nothing else. `unheard` says what became of a role that its entry has
started and that has written nothing of itself.
"""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import math
import os
import plistlib
import re
import stat
import subprocess
import sys
import threading
import time
from pathlib import Path
from typing import Callable, Iterator

from jobos import files, logfile, own_files, paths, programs

ROLES = ("server", "client")

_NOUN = {"server": "server", "client": "recorder", "icon": "icon"}
"""What a person calls the program of each role."""

_WORDS = {"server": "server", "client": "client", "icon": "client icon"}
"""What comes after `jobos` in the commands of each role, as in `jobos client icon run`."""

STOP_SECONDS = 60
"""How long an entry gives its role to end before the system ends it by force. The recorder
ends its encoders, which close their files, and then delivers its last recordings."""

TOOL_SECONDS = 120
"""How long one call of a system tool may take. Stopping an entry waits for its role to end."""

POLL_SECONDS = 0.5
"""How often a role that was told to end, or one that was started, is looked at again."""

STILL_SECONDS = 10
"""After how many seconds somebody who waits is told that the command does too (`still_waiting`)."""

STARTED_SECONDS = 5
"""For how long `on` looks for a role that it has started, before it asks the system whether
the role has ended."""

AGENT = "tech.jobos"
"""What the labels of the launchd agents begin with."""

SYSTEM_PATH = "/usr/bin:/bin:/usr/sbin:/sbin"
"""The `PATH` launchd gives an agent, which is where macOS keeps its own programs."""

RUN_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
"""The key of the account's registry whose values Windows runs at each login."""

APPROVED_KEY = r"Software\Microsoft\Windows\CurrentVersion\Explorer\StartupApproved\Run"
"""The key in which Windows notes which values of `RUN_KEY` it runs, each under the value's name."""

DETACHED = 0x00000008 | 0x00000200
"""DETACHED_PROCESS and CREATE_NEW_PROCESS_GROUP: a process without the console of the
terminal that started it, which a Ctrl-C in that terminal does not reach."""

_UNIT = """[Unit]
Description=JobOS {noun}

[Service]
ExecStart={command}
Restart=on-failure
RestartSec=10
{more}TimeoutStopSec={stop}
# Where the memory runs out and Linux ends one of the programs that this one has started, the
# others go on.
OOMPolicy=continue

[Install]
WantedBy=default.target
"""

_ENDS = ("# The stop signal goes to the main process alone, which ends what it started itself and\n"
         "# closes its recordings. It has a minute for that.\nKillMode=mixed\n")
_ENDS_ITS_FACE = ("# The stop signal goes to the main process alone, which ends the program that "
                  "shows the icon.\n# What a click has started goes on, such as a browser.\n"
                  "KillMode=process\n")

_WAITS_LONGER = "RestartSteps=5\nRestartMaxDelaySec=300\n"
"""What the server's unit holds beside `RestartSec=`: systemd waits longer after each failure,
in five steps from those ten seconds to five minutes, and five minutes from then on."""

_NOT_AGAIN = ("# A recorder that refuses its settings ends with this status, and would refuse them "
              "again.\nRestartPreventExitStatus={status}\n")
"""What the recorder's unit holds there: the status of the one failure after which systemd does not
start the recorder again."""


class Unsupported(Exception):
    """This system or this login has no way of starting a program at login. The text is a
    sentence for the person, and says what to do instead."""


class Failed(Exception):
    """The system's tool refused. The text says what it answered."""


class NotRunning(Exception):
    """The entry is installed, and its role does not run.

    The text is what `on` says of the role in the place of its start, for the standard
    error. `installed` is the sentence about the entry, which holds all the same and is
    printed first. `started` is whether the role was started and has ended since: it is
    False where the role's settings, or an ffmpeg that is missing, kept `on` from starting it.
    """

    def __init__(self, installed: str, said: str, started: bool) -> None:
        super().__init__(said)
        self.installed, self.started = installed, started


# -- what the commands and other code call ---------------------------------------------------

def add_parser(actions: argparse._SubParsersAction, role: str) -> None:
    """Register `jobos ROLE autostart on|off|status` among the actions of a role."""
    noun = _NOUN[role]
    parser = actions.add_parser(
        "autostart", help=f"start the {noun} when you log in, or stop doing so")
    parser.add_argument("switch", choices=("on", "off", "status"),
                        help=f"on: install the entry and start the {noun}; off: stop it and "
                             "remove the entry; status: say which of the two holds")
    parser.set_defaults(run=_command, role=role)


def _command(args: argparse.Namespace) -> int:
    code = 0
    try:
        if args.switch == "on":
            print(on(args.role))
        elif args.switch == "off":
            print(off(args.role))
        else:
            print(status(args.role)["detail"])
    except NotRunning as kept:
        # What was done is said as what was done, and what was not as an error.
        print(kept.installed, flush=True)
        print(f"jobos: {kept}", file=sys.stderr)
        code = 1
    except (Unsupported, Failed) as error:
        print(f"jobos: {error}", file=sys.stderr)
        return 1
    if args.role == "client" and args.switch != "status":
        from jobos.client import icon

        icon.follow(args.switch)
    return code


def on(role: str, asks: bool = False) -> str:
    """Install the entry that starts `role` at login, and start the role. Returns the
    sentences to print. `asks` is whether the caller goes on to have macOS ask the person
    for what the recorder needs, as `jobos setup` does. What there is to know of macOS's
    questions is then left to the caller, who says it when they come. That caller sets the
    recorder up on this computer as well. A logout from Linux ends both, so nothing is said of
    the server's end there.

    With the entry in place and the role running, nothing is changed. A role that runs
    already, started by hand, is not started a second time: the entry is installed and takes
    over at the next login. Raises `Unsupported` where there is no way to start a program at
    login and where the role would lack ffmpeg because this shell finds none, and `Failed`
    with what the system's tool answered when it refused.

    A role whose program would refuse its settings is not started: the entry is installed,
    and `NotRunning` is raised with the program's own sentence and with when the role
    starts. Nothing is ended for it either. A role that still runs from an older entry took
    its settings when it started, and would not come back. The same goes for a recorder that
    would find no ffmpeg on the `PATH` that systemd gives it.

    A role that was started and has ended by the time `STARTED_SECONDS` are over raises
    `NotRunning` as well, with where what it printed can be read. One that is alive and has
    not come up by then is no failure, and the sentences say so.
    """
    way, noun = _way(role), _NOUN[role]
    refused = None
    try:
        way.ready()
        there = runs(role)
        if there and way.current():
            changed, off = _switch_on(way), _switched_off(way)
            return (f"{_capital(way.how)} is already installed, and the {noun} runs. "
                    + (changed or "Nothing was changed.")
                    + (f"\nThe {noun} does not start when you log in: {off}" if off else ""))
        active = way.active()
        by_hand = there and not active
        if isinstance(way, _Systemd):
            # systemd calls a unit active until its process has ended, and a server that was
            # told to end has ceased to answer before that. A unit that is left alone at
            # that moment ends well, and nothing starts it again. So only a role that runs
            # makes its unit one to leave alone.
            active = active and there
        left_alone = by_hand or there and role == "icon"
        if not left_alone:
            refused = _refusal(role)
        lacks = _lacks_ffmpeg(role, way, start=not left_alone and not refused)
        if lacks and not isinstance(way, _Systemd):
            raise Unsupported(lacks)
        # A unit names no ffmpeg, so it is right as soon as there is one. It is installed then, and
        # nothing is started.
        refused = refused or lacks
        # Before the entry is written and the role is started: where the system refuses this,
        # nothing has been done.
        changed = _switch_on(way)
        if refused or left_alone:
            way.install(start=False, active=False)
        else:
            way.install(start=True, active=active)
    except OSError as error:
        raise Failed(f"{way.how} could not be installed: {error}") from None
    off = _switched_off(way)
    said = [f"{_capital(way.how)} is installed" + (
        f", but the {noun} does not start when you log in: {off}" if off else
        f": the {noun} starts when you log in.") + (f" {changed}" if changed else "")]
    if refused:
        # What is wrong is not always the file: it can be the package of a capture module.
        raise NotRunning(said[0], f"{refused}\nThe {noun} starts once that is corrected, at the "
                                  f"next login or with `{_switch(role)} on` again.",
                         started=False)
    if by_hand:
        said.append(f"The {noun} runs already, started by hand, and was left alone. The entry "
                    f"takes over at the next login, or at once if you stop the running {noun} "
                    f"and run `{_switch(role)} on` again.")
    elif left_alone:
        pass        # Nothing was done to it.
    elif _came_up(role):
        said.append(f"The {noun} was started now.")
    elif way.alive() is False:
        raise NotRunning(said[0], f"the {noun} ended right after its start. {way.printed()}",
                         started=True)
    else:
        said.append(f"The {noun} was started and had not come up within {STARTED_SECONDS} "
                    f"seconds. `{_switch(role)} status` says later whether it runs.")
    if role == "server" and isinstance(way, _Launchd) and not off:
        said.append(way.notice())
    # A way's notes are about a role that its entry started. The way is told when the role
    # that runs now is one that a person started, of which a note may not be true. The notes
    # of launchd's way are all about macOS's questions.
    if not (asks and isinstance(way, (_Launchd, _Systemd))):
        said += way.notes(by_hand)
    return "\n".join(said)


def off(role: str) -> str:
    """Stop what the entry for `role` started and remove the entry. A role that runs because
    a person started it by hand is left running. Returns the sentences to print, which say
    which of the two it was, or that there was no entry. Raises as `on` does."""
    way, noun = _way(role), _NOUN[role]
    try:
        if not way.exists():
            return (f"Nothing starts the {noun} when you log in: {way.how} is not installed. "
                    "Nothing was changed.")
        by_hand = runs(role) and not way.active()
        way.remove()
    except OSError as error:
        raise Failed(f"{way.how} could not be removed: {error}") from None
    removed = f"{_capital(way.how)} is removed: the {noun} no longer starts when you log in."
    if by_hand:
        return (f"{removed}\nThe {noun} that runs now was started by hand and was left alone."
                + ("" if role == "icon" else f" `jobos {role} stop` ends it."))
    return f"{removed} What the entry had started is stopped."


def roles() -> tuple[str, ...]:
    """The roles that have an entry on this system: `ROLES`, and the icon where JobOS has one."""
    from jobos.client import icon

    return (*ROLES, "icon") if icon.has_face() else ROLES


def longest_stop(role: str) -> int:
    """For how many seconds at the most an entry waits for its role to end. systemd and launchd end
    it by force after `STOP_SECONDS`, and on Windows it is left to run then."""
    if _system() != "win32":
        return STOP_SECONDS + 10
    from jobos.client import cli, icon
    from jobos.server import running

    return {"server": running, "icon": icon}.get(role, cli).STOP_SECONDS


def at_the_most(sentence: str, seconds: float) -> str:
    """`sentence`, which says what a person waits for and has no period, and for how long that can
    be."""
    minutes = max(1, math.ceil(seconds / 60))
    return (f"{sentence}. This takes {'a minute' if minutes == 1 else f'{minutes} minutes'} at the "
            "most.")


@contextlib.contextmanager
def still_waiting(say: Callable[[str], object], sentence: str, seconds: float) -> Iterator[None]:
    """Have `say` print once that something still waits (`at_the_most`), where what is done here
    takes longer than `STILL_SECONDS`. Whoever reads nothing for a minute takes the command for one
    that hangs. After the end of this nothing is printed any more."""
    def tells() -> None:
        with contextlib.suppress(OSError, ValueError):      # the terminal is gone
            say(at_the_most(sentence, seconds))

    timer = threading.Timer(STILL_SECONDS, tells)
    timer.daemon = True
    timer.start()
    try:
        yield
    finally:
        timer.cancel()
        timer.join()


def told(role: str) -> dict:
    """What a role has written about itself, as `jobos`, the JobOS that it runs from, and `pid`, the
    number of its process. One that was killed leaves it. Empty where there is nothing."""
    dirs = paths.dirs()
    if role == "server":
        from jobos.server import running

        return _wrote(running.state_file(dirs))
    if role == "icon":
        from jobos.client import icon

        return icon.told(dirs)
    from jobos.client import pairing

    return _wrote(pairing.recorder_dir(dirs) / "status.json")


def refresh(role: str) -> bool | None:
    """Write the entry of `role` anew where it is not as `on` would write it now, as after an
    update of JobOS. Returns whether it was written, and None where no entry is installed. Raises
    as `on` does.

    No role is started or ended for it, and the entry is neither enabled nor disabled: one that
    the person has switched off stays off, and where there is none, none is made. A role that
    runs goes on as it was started, and the entry counts from its next start on.
    """
    way = _way(role)
    try:
        if not way.exists():
            return None
        if isinstance(way, _Systemd):
            # What `current` and `install` know of a unit is one that is enabled.
            before, text = way.path.read_bytes(), way.text().encode("utf-8")
            if before == text:
                return False
            files.write_atomic(way.path, text)
            try:
                _do("systemctl", "--user", "daemon-reload")
            except Failed:
                # So that the next call finds something to do. systemd goes by what it has read.
                files.write_atomic(way.path, before)
                raise
        elif way.current():
            return False
        else:
            way.install(start=False, active=False)
    except OSError as error:
        # An error of the registry names no path.
        raise Failed(f"{way.how} could not be written anew: "
                     f"{paths.refused(error) or error.strerror or error}") from None
    return True


def status(role: str) -> dict:
    """How things stand for `role`, without changing anything:

    `installed`  whether the entry is in place
    `starts`     whether it starts the role at login: it is in place, and no person is known to
                 have switched it off in the system's settings
    `running`    whether the role runs now, however it was started; None if that cannot be told
    `how`        the entry by its name in the system's own tools; empty where there is no way
    `detail`     the same in sentences, as `jobos ROLE autostart status` prints them, and
                 whether a server that runs was started from another JobOS than this one
    """
    noun = _NOUN[role]
    try:
        there = runs(role)
    except OSError:
        there = None
    now = {True: f"The {noun} runs now.", False: f"The {noun} does not run now.",
           None: f"Whether the {noun} runs now cannot be told."}[there]
    if there and role == "server":
        now += _of_another_jobos()
    try:
        way = _way(role)
    except Unsupported as none:
        return {"installed": False, "starts": False, "running": there, "how": "",
                "detail": f"{none}\n{now}"}
    try:
        installed = way.installed()
    except (Failed, OSError):
        installed = False
    off = _switched_off(way) if installed else ""
    if off:
        entry = f"The {noun} does not start when you log in: {way.how} is installed, but {off}"
    elif installed:
        entry = f"The {noun} starts when you log in: {way.how} is installed."
    else:
        entry = (f"Nothing starts the {noun} when you log in: {way.how} is not installed. "
                 f"`{_switch(role)} on` installs it.")
    return {"installed": installed, "starts": installed and not off, "running": there,
            "how": way.how, "detail": f"{entry}\n{now}"}


def has_entry(role: str) -> bool:
    """Whether the entry that starts `role` at login is installed. A system that cannot be asked
    reads as one without it. It is not asked whether the role runs, as `status` asks, so a server
    can ask this about itself."""
    try:
        return _way(role).installed()
    except (Unsupported, Failed, OSError):
        return False


def start_with(role: str) -> str:
    """The command that a person is told where `role` does not run. Where an entry starts it at
    login, that is the one that has the entry start it, now and at every login. The other one fills
    the terminal in which it is typed, the role ends with that window, and nothing runs then before
    the next login."""
    return f"{_switch(role)} on" if has_entry(role) else f"jobos {_WORDS[role]} run"


def unheard(role: str) -> str:
    """What became of a role whose entry is installed and which has written nothing of itself so
    far, with where what it printed can be read. `on` has started such a role already, and once
    more would end the same way, so whoever tells of the role names this in the place of `on`.

    Empty where the system knows of no start that failed and of none that goes on. That is so of an
    entry that was installed while the role's settings were refused, and `on` is what starts the
    role there."""
    way = _way(role)
    try:
        failed = way.failed()
    except Failed:
        failed = None
    if failed is None:
        return ""
    what = ("ended right after its start" if failed else
            "was started, and nothing shows that it has run")
    return f"The {_NOUN[role]} {what}. {way.printed()}"


def _of_another_jobos() -> str:
    """The line about a server that runs and was started from another JobOS than the one that
    this command belongs to, which is the installed one. Empty where it was not.

    The server's state file names the JobOS that it was started from, as `jobos --version`
    gives it. A file without that name was written by a server that is older than the key.
    """
    from jobos import about
    from jobos.server import running

    wrote = _wrote(running.state_file(paths.dirs()))
    was, installed = wrote.get("jobos"), about.version()
    if not wrote or was == installed:
        # Without a file the server has ended since it was looked for.
        return ""
    which = (f"JobOS {was}, and JobOS {installed} is installed." if was else
             f"a JobOS that is older than the installed one, {installed}.")
    return (f"\nThe server was started from {which} To start it again from the installed one: "
            "`jobos server stop`, then whatever started it, which for a start at login is "
            "`jobos server autostart on`.")


def _switched_off(way) -> str:
    """The end of a sentence that says why an installed entry does not start its role at
    login; empty where nothing is known to keep it from that. macOS and Windows are asked, in
    whose settings a person can switch an entry off."""
    return way.switched_off() if isinstance(way, (_Launchd, _RunKey)) else ""


def _switch_on(way) -> str:
    """Switch an entry of Windows on again that a person has switched off in its settings.
    Returns the sentence that says so, and nothing where it was not switched off. On a Mac the
    person does that, and `_switched_off` says where."""
    return way.switch_on() if isinstance(way, _RunKey) else ""


def runs(role: str) -> bool:
    """Whether the role runs now for this installation, however it was started. The server
    is looked for by its state file, as the command that stops it looks. The recorder is
    asked for of the lock on its ring. Where that lock does not tell, it is looked for by the
    process that its status file names or, on Windows, by the age of that file's status. The icon
    is asked for of a lock too."""
    dirs = paths.dirs()
    if role == "server":
        from jobos.server import running

        return running.find(dirs) is not None
    if role == "icon":
        from jobos.client import icon

        return icon.runs(dirs)
    from jobos.client import cli, describe, pairing

    held = cli._held(dirs)
    if held is not None:
        return held
    if _starts_are_told():
        return cli._recorder_pid(dirs) is not None
    # No lock tells, and no start of the process tells the recorder from another program
    # that has its number by now. So its status has to be a new one, and must not say that
    # the recorder stopped.
    return describe.runs(_wrote(pairing.recorder_dir(dirs) / "status.json"), time.time())


def _came_up(role: str) -> bool:
    """Whether the role that was started a moment ago runs: looked for as `status` looks,
    every `POLL_SECONDS` for `STARTED_SECONDS` at most. Where it cannot be told whether the
    role runs, it is not said to have ended."""
    deadline = time.monotonic() + STARTED_SECONDS
    while True:
        try:
            if runs(role):
                return True
        except OSError:
            return True
        if time.monotonic() >= deadline:
            return False
        time.sleep(POLL_SECONDS)


def _refusal(role: str) -> str | None:
    """The sentence with which the program of `role` would refuse its settings if it were
    started now, as that program prints it after `jobos: `. None where it would take them.
    What the recorder's settings name to record with is looked at too, and an ffmpeg that is
    not found is left out: that is no matter of the settings alone (`_lacks_ffmpeg`).

    The settings are read as the program reads them when it starts: the server's file, the
    address in it and the days in it as `jobos.server.run.serve` does, and the recorder's
    file as `jobos client run` does. The icon has none that could keep it from starting.
    """
    if role == "icon":
        return None
    dirs = paths.dirs()
    if role == "server":
        from jobos.server import retention, run

        try:
            configured = run.checked_settings(dirs)
            run.parse_listen(configured.get("listen") or run.DEFAULT_LISTEN)
            retention.keep_days(configured)
        except ValueError as error:
            return str(error)
        return None
    from jobos.client.recorder import supervisor

    settings = supervisor.settings_path()
    try:
        cfg = supervisor.load_config(settings)
    except (OSError, ValueError) as error:
        return f"cannot read {settings}: {error}"
    reason = supervisor.cannot_start(cfg, ffmpeg=False)
    return f"{reason} ({settings})" if reason else None


def _ffmpeg(role: str) -> str:
    """The ffmpeg that the settings of `role` name, a path or a name to look up on the `PATH`,
    and `ffmpeg` where they name none. Whether the settings are taken is not judged here
    (`_refusal`)."""
    name = "server.json" if role == "server" else "recorder.json"
    named = _wrote(paths.dirs().config / name).get("ffmpeg")
    return named if isinstance(named, str) else "ffmpeg"


def _lacks_ffmpeg(role: str, way, start: bool) -> str:
    """What to say where `role` would not find ffmpeg, and empty where it finds one or where that
    is not known. `start` is whether `on` is about to start the role.

    What counts is the `PATH` that the role gets. A launchd agent has the directory in which this
    shell finds ffmpeg, and a role that `on` starts on Windows has the `PATH` of this shell. A
    systemd unit has that of the service manager. There only the recorder is asked for: the server
    starts without ffmpeg, and looks for it whenever it needs it. The icon needs none. That its
    agent names the directory of one is for a recorder that is started from its menu.

    A setting that names a program which is not there does not count. Beside an ffmpeg that is
    found, it is left to the role, which refuses it when it starts."""
    if role == "icon":
        return ""
    from jobos.client.recorder import needs

    system, path = _system(), None
    if isinstance(way, _Launchd):
        found = way.ffmpeg()
    elif isinstance(way, _RunKey) and start:
        found = programs.find("ffmpeg", system)
    elif isinstance(way, _Systemd) and role == "client" and (path := login_path()) is not None:
        found = programs.find("ffmpeg", system, path)
    else:
        return ""
    if found or programs.find(_ffmpeg(role), system, path):
        return ""
    if path is not None:
        return ("the recorder does not start without ffmpeg: "
                f"{needs.no_ffmpeg(_ffmpeg(role), 'linux')}.")
    if programs.of_hermes("ffmpeg"):
        return (f"Nothing was changed: {needs.no_ffmpeg('ffmpeg', system)}, then run `jobos {role} "
                "autostart on` again.")
    return (f"This shell finds no ffmpeg, which the {_NOUN[role]} needs, so nothing was changed: "
            f"run `jobos {role} autostart on` in a terminal in which `ffmpeg -version` answers.")


def login_path() -> str | None:
    """The `PATH` of a program that systemd starts at login. It is that of the account's service
    manager, and can lack directories that a terminal has. None where no manager answers, or where
    it does not name one."""
    from jobos.client.recorder import linux

    try:
        asked = _ask("systemctl", "--user", "show-environment")
    except Failed:
        return None
    return linux.environment(asked.stdout).get("PATH") if asked.returncode == 0 else None


def _starts_are_told() -> bool:
    """Whether the system tells when a process started. Windows does not."""
    return sys.platform != "win32"


def _wrote(path: Path) -> dict:
    """The JSON object in the file at `path`, a role's settings or what the role wrote about
    itself; nothing when the file is missing or cannot be read."""
    try:
        found = files.read_json(path)
    except (OSError, ValueError):
        return {}
    return found if isinstance(found, dict) else {}


# -- what an entry is made of ----------------------------------------------------------------

def _system() -> str:
    return sys.platform


def _python() -> str:
    """The Python that runs this installation."""
    return sys.executable


def _uid() -> int:
    return os.getuid()


def program(name: str) -> list[str] | None:
    """A tool of the system as the start of a command; None when the `PATH` has none."""
    found = programs.which(name)
    return [found] if found else None


def _home() -> str | None:
    """The directory of `JOBOS_HOME`, absolute, when this copy of JobOS is set apart by one."""
    root = os.environ.get("JOBOS_HOME")
    return str(Path(root).expanduser().absolute()) if root else None


def _suffix() -> str:
    """What the names of a copy's entries carry to tell them from another copy's."""
    home = _home()
    return hashlib.sha256(home.encode("utf-8")).hexdigest()[:8] if home else ""


def command(role: str) -> list[str]:
    """What an entry runs: the role, through this installation's Python and for its home.

    Without `-P` Python looks for each module in the current directory first. At login that is the
    home of the account on Linux, `/` on macOS and `System32` on Windows. A file there with the
    name of a module of Python's own, such as `calendar.py`, would be run in the place of that one,
    and the role would not start."""
    home = _home()
    return [_python(), "-P", "-m", "jobos", *(["--home", home] if home else []),
            *_WORDS[role].split(), "run"]


def _switch(role: str) -> str:
    """The command that has `on`, `off` and `status` for the entry of a role."""
    return "jobos client icon" if role == "icon" else f"jobos {role} autostart"


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _way(role: str):
    """This system's way of starting `role` at login."""
    system = _system()
    if system.startswith("linux"):
        return _Systemd(role)
    if system == "darwin":
        return _Launchd(role)
    if system == "win32":
        return _RunKey(role)
    raise Unsupported(f"JobOS knows no way of starting a program at login on this system "
                      f"({system}). Start the {_NOUN[role]} by hand with: jobos {_WORDS[role]} "
                      "run")


# -- the system's tools ----------------------------------------------------------------------

def _ask(name: str, *words: str) -> subprocess.CompletedProcess:
    """One call of a system tool, with what it printed. Raises `Failed` when the tool is not
    there or does not end."""
    start = program(name)
    if start is None:
        raise Failed(f"the program `{name}` was not found")
    try:
        return subprocess.run(start + list(words), capture_output=True, text=True,
                              errors="replace", stdin=subprocess.DEVNULL, timeout=TOOL_SECONDS)
    except (OSError, subprocess.TimeoutExpired) as error:
        raise Failed(f"`{name} {' '.join(words)}` failed: {error}") from None


def _do(name: str, *words: str) -> None:
    """A call that has to succeed. Raises `Failed` with the tool's last line when it does not."""
    done = _ask(name, *words)
    if done.returncode != 0:
        said = (done.stderr.strip() or done.stdout.strip()).splitlines()
        raise Failed(f"`{name} {' '.join(words)}` failed: "
                     f"{said[-1] if said else 'it said nothing'}")


def _yes(name: str, *words: str) -> bool:
    """Whether a tool answers a question with yes, which the tools here do by ending well."""
    try:
        return _ask(name, *words).returncode == 0
    except Failed:
        return False


# -- Linux -----------------------------------------------------------------------------------

def _config_home() -> Path:
    """`XDG_CONFIG_HOME` as the XDG rules read it: a relative path there does not count."""
    value = os.environ.get("XDG_CONFIG_HOME")
    return Path(value) if value and os.path.isabs(value) else Path.home() / ".config"


def _systemd_word(word: str) -> str:
    """One word of a command as systemd reads it back unchanged from an `ExecStart=` line.

    systemd replaces `%` specifiers and `$` variables in a command and splits it at blanks.
    So both signs are doubled, and a word that holds anything but plain characters stands in
    double quotes, with the quote and the backslash escaped.
    """
    doubled = word.replace("%", "%%").replace("$", "$$")
    if re.fullmatch(r"[\w%$@:,./+=-]+", doubled):
        return doubled
    return '"' + doubled.replace("\\", "\\\\").replace('"', '\\"') + '"'


class _Systemd:
    """A systemd user unit in the account's own unit directory."""

    def __init__(self, role: str) -> None:
        self.role = role
        suffix = _suffix()
        self.unit = f"jobos-{suffix + '-' if suffix else ''}{role}.service"
        self.path = _config_home() / "systemd" / "user" / self.unit
        self.how = f"the systemd user unit {self.unit}"

    def words(self) -> list[str]:
        """The command that systemd runs. systemd refuses a program whose path holds an
        apostrophe, a double quote or a backslash, and does not find one with a dollar sign. In a
        word behind the program it takes them all. So the program is `env`, which becomes the
        Python that it is given. `env` takes a word with an equals sign for a variable, and
        systemd does not mind that sign, so a Python with one in its path is the program
        itself."""
        words = command(self.role)
        return words if "=" in words[0] else ["/usr/bin/env", *words]

    def text(self) -> str:
        if self.role == "server":
            more = _WAITS_LONGER + _ENDS
        elif self.role == "icon":
            more = _ENDS_ITS_FACE
        else:
            from jobos.client.recorder import supervisor

            more = _NOT_AGAIN.format(status=supervisor.SETTINGS_REFUSED) + _ENDS
        return _UNIT.format(
            noun=_NOUN[self.role], stop=STOP_SECONDS, more=more,
            command=" ".join(_systemd_word(word) for word in self.words()))

    def ready(self) -> None:
        if not _yes("systemctl", "--user", "show-environment"):
            raise Unsupported(
                "This login has no systemd user manager, which is what starts a program at "
                "login on this system (`systemctl --user` does not answer). Start the "
                f"{_NOUN[self.role]} by hand with: jobos {_WORDS[self.role]} run")
        if self.role == "icon":
            from jobos.client import icon_linux

            if lacks := icon_linux.missing(None):
                raise Unsupported(lacks)

    def exists(self) -> bool:
        return self.path.is_file()

    def installed(self) -> bool:
        return self.exists() and _yes("systemctl", "--user", "is-enabled", self.unit)

    def current(self) -> bool:
        """Whether the unit is there as `install` would leave it."""
        return (self.exists() and self.path.read_text(encoding="utf-8") == self.text()
                and self.installed())

    def active(self) -> bool:
        """Whether systemd calls the unit active, as it does until the unit's process has
        ended."""
        return _yes("systemctl", "--user", "is-active", self.unit)

    def install(self, start: bool, active: bool) -> None:
        """Write the unit, enable it and, with `start`, have it run the role. `active` is
        whether the role runs as this unit already."""
        text = self.text()
        changed = not self.exists() or self.path.read_text(encoding="utf-8") != text
        if changed:
            files.write_atomic(self.path, text)
            _do("systemctl", "--user", "daemon-reload")
        _do("systemctl", "--user", "enable", self.unit)
        if start and (changed or not active):
            # A unit that runs keeps the command it was started with, so one whose file
            # changed is started anew. A unit that does not run is started with `restart`
            # too, and neither with `start` nor by enabling it with `--now`, which is a
            # start. It may be one that failed and that systemd waits to start again. A
            # start of such a unit is honored at once and leaves systemd's count of its
            # restarts as it is, which was seen with systemd 257. The wait of the server's
            # unit grows with that count, so a server that later failed once would be
            # started again after five minutes and not after ten seconds. `restart` sets
            # the count back, and starts a unit that is stopped as `start` does. It may also
            # be a unit whose process is still ending. A start does nothing for one that
            # systemd calls active, and `restart` waits for the end of that process first.
            _do("systemctl", "--user", "restart", self.unit)

    def alive(self) -> bool | None:
        """Whether the process that the unit started is alive. systemd gives its number, and
        0 where none is. None where systemd does not tell."""
        try:
            asked = _ask("systemctl", "--user", "show", "-p", "MainPID", "--value", self.unit)
        except Failed:
            return None
        number = asked.stdout.strip()
        return number != "0" if number.isdecimal() else None

    def failed(self) -> bool | None:
        """What became of the last start: True where it ended in a failure, False where its process
        is alive, and None where neither is known. systemd keeps the result of a start until the
        next one, also while it waits for that. Of a unit that was never started and of one whose
        program has ended well the result is `success`."""
        asked = _ask("systemctl", "--user", "show", "-p", "MainPID", "-p", "Result", self.unit)
        told = dict(line.split("=", 1) for line in asked.stdout.splitlines() if "=" in line)
        if told.get("MainPID", "0") != "0":
            return False
        return True if told.get("Result", "success") != "success" else None

    def remove(self) -> None:
        _do("systemctl", "--user", "disable", "--now", self.unit)
        files.remove(self.path)
        _do("systemctl", "--user", "daemon-reload")

    def printed(self) -> str:
        """Where what the unit's role printed can be read: systemd keeps it in the journal."""
        return f"`journalctl --user -u {self.unit}` shows what it printed."

    def notes(self, by_hand: bool) -> list[str]:
        """For the server: that it stops at logout, where the account does not linger. That
        is so of the server that the unit starts, now or at the next login, so it is said
        with `by_hand` too."""
        if self.role != "server":
            return []
        try:
            asked = _ask("loginctl", "show-user", str(_uid()), "-p", "Linger", "--value")
        except Failed:
            return []
        if asked.returncode != 0 or asked.stdout.strip().removeprefix("Linger=") != "no":
            return []
        return ["It stops when you log out, because this account does not linger. "
                "`loginctl enable-linger` keeps it running."]


# -- macOS -----------------------------------------------------------------------------------

class _Launchd:
    """A launchd agent in the account's `Library/LaunchAgents`, which launchd loads at every
    login of the account at the screen."""

    def __init__(self, role: str) -> None:
        self.role = role
        suffix = _suffix()
        self.label = f"{AGENT}.{role}{'.' + suffix if suffix else ''}"
        self.path = Path.home() / "Library" / "LaunchAgents" / f"{self.label}.plist"
        self.how = f"the launchd agent {self.label}"
        self.domain = f"gui/{_uid()}"
        self.service = f"{self.domain}/{self.label}"

    def helper(self) -> str:
        """The program of the helper application, where the recorder finds it."""
        from jobos.client.recorder import macos

        settings = files.read_json(paths.dirs().config / "recorder.json")
        return macos.app_program(settings if isinstance(settings, dict) else {})

    def words(self) -> list[str]:
        """The command that launchd runs."""
        if self.role == "client":
            # macOS holds the program that launchd starts responsible for all that it starts,
            # and gives the permission to record to that program. So launchd starts the helper
            # application, which holds the permissions and runs the recorder as its child.
            return [self.helper(), "run", *command(self.role)]
        if self.role == "icon":
            # It shows the icons and the notifications of applications alone. So this one shows
            # JobOS's, and has the program that decides over them as its child.
            return [self.helper(), "face", *command(self.role)]
        return command(self.role)

    def definition(self) -> bytes:
        """The agent's file: the role is started when the agent is loaded and again after a
        failure, has a minute to end, and writes to a log in the state directory.

        What records and the icon are interactive, which gives them the turns of an application.
        An agent that names no type is held back by launchd, and beside programs that take every
        processor it records neither the screen nor the sound. The server names none, because its
        heavy work is to give way."""
        log = str(paths.dirs().state / f"{self.role}.log")
        ffmpeg = self.ffmpeg()
        return plistlib.dumps({
            "Label": self.label,
            "ProgramArguments": self.words(),
            "RunAtLoad": True,
            "KeepAlive": {"SuccessfulExit": False},
            "ExitTimeOut": STOP_SECONDS,
            "StandardOutPath": log,
            "StandardErrorPath": log,
            "EnvironmentVariables": {"PATH": ":".join(
                ([ffmpeg] if ffmpeg else []) + [SYSTEM_PATH])},
        } | ({} if self.role == "server" else {"ProcessType": "Interactive"}))

    def ffmpeg(self) -> str:
        """The directory of ffmpeg for the agent's `PATH`, because launchd's own lacks the
        directories of package managers: the one in which this shell finds it, else the one
        that the installed agent names, as long as an ffmpeg is in it, else that of Homebrew
        (`programs.find`). Empty without any.

        The program is the one that the settings name. Where they name it by a path, which
        needs no directory, or name one that is not found, it is `ffmpeg`, as for a role
        without that setting."""
        try:
            agent = plistlib.loads(self.path.read_bytes())
            kept = agent["EnvironmentVariables"]["PATH"].removesuffix(SYSTEM_PATH)
        except Exception:
            # No file, one that is no agent's, or an agent without a `PATH`.
            kept = ""
        # An empty place would be the directory in which this command is run.
        places = os.pathsep.join(filter(None, (os.environ.get("PATH"), kept.removesuffix(":"))))
        for name in (_ffmpeg(self.role), "ffmpeg"):
            found = None if os.path.dirname(name) else programs.find(name, "darwin", places)
            if found:
                return os.path.dirname(found)
        return ""

    def ready(self) -> None:
        noun = _NOUN[self.role]
        if program("launchctl") is None:
            raise Unsupported(
                "`launchctl`, which is what starts a program at login on this system, was not "
                "found." + ("" if self.role == "icon" else
                            f" Start the {noun} by hand with: jobos {self.role} run"))
        if self.role == "icon":
            helper, build = self.helper(), ("`jobos client helper build`, then run `jobos client "
                                            "icon on` again.")
            if not os.path.exists(helper):
                raise Unsupported(
                    f"The helper application is not at {helper}. macOS shows the icons of "
                    f"applications alone, so that one shows JobOS's. Build it with {build}")
            if not _yes(helper, "face"):
                raise Unsupported(f"The helper application at {helper} is older than this JobOS "
                                  f"and shows no icon. Build it anew with {build}")
        if self.role == "client" and not os.path.exists(self.helper()):
            raise Unsupported(
                f"The helper application is not at {self.helper()}. macOS gives the permission "
                "to record to that application, and the entry starts the recorder through it. "
                "Build it with `jobos client helper build`, then run `jobos client autostart "
                "on` again. Until then, start the recorder by hand with: jobos client run")

    def exists(self) -> bool:
        return self.path.is_file()

    installed = exists

    def switched_off(self) -> str:
        """Where the person has switched the agent off under Login Items, the end of the
        sentence that says so, and otherwise nothing.

        macOS tells this to an application, so the helper application is asked. Where it is
        not there, or is one of an older JobOS, which has no such answer, nothing is known.
        """
        try:
            said = _ask(self.helper(), "agent", str(self.path)).stdout.strip()
        except (Failed, OSError):
            return ""
        # macOS lists an agent by the file name of the program that launchd starts.
        return (f"{Path(self.words()[0]).name} is switched off in System Settings, under "
                "General, Login Items. Switch it on there." if said == "off" else "")

    def current(self) -> bool:
        """Whether the agent's file is there as `install` would leave it."""
        return self.exists() and self.path.read_bytes() == self.definition()

    def active(self) -> bool:
        """Whether launchd has the agent loaded."""
        return _yes("launchctl", "print", self.service)

    def install(self, start: bool, active: bool) -> None:
        wanted = self.definition()
        if start and active:
            # launchd reads an agent's file when it loads the agent, and starts a program
            # again that has ended well only by loading the agent anew.
            self.unload()
        if not self.exists() or self.path.read_bytes() != wanted:
            files.write_atomic(self.path, wanted)
        # launchd makes the log, but not the directory it is in.
        paths.prepare(paths.dirs())
        self.close_log()
        if start:
            _do("launchctl", "bootstrap", self.domain, str(self.path))

    def close_log(self) -> None:
        """Make the log before launchd does, which makes one that every account can read, and close
        one that it has made. A role that starts looks only through a directory that is open to
        others (`own_files.close_to_others`). What cannot be closed stays as it is, as there."""
        log = paths.dirs().state / f"{self.role}.log"
        with contextlib.suppress(OSError):
            if not os.path.lexists(log):
                files.write_atomic(log, b"", private=True)
            elif own_files.of_this_account(log, stat.S_ISREG):
                os.chmod(log, 0o600)

    def alive(self) -> bool | None:
        """Whether the process that launchd started is alive. launchd gives the agent's
        state, and the number of its process while there is one. None where it gives no
        state."""
        try:
            said = _ask("launchctl", "print", self.service).stdout
        except Failed:
            return None
        if re.search(r"^\s*pid = \d", said, re.MULTILINE):
            return True
        return False if re.search(r"^\s*state = ", said, re.MULTILINE) else None

    def failed(self) -> bool | None:
        """What became of the last start, as `_Systemd.failed` gives it. launchd tells the number
        of the process while there is one, and the code with which the last one ended."""
        said = _ask("launchctl", "print", self.service).stdout
        if re.search(r"^\s*pid = \d", said, re.MULTILINE):
            return False
        return True if re.search(r"^\s*last exit code = [1-9]", said, re.MULTILINE) else None

    def unload(self) -> None:
        """Have launchd end the agent's program and forget the agent, and wait until it has.

        launchd answers at once. Of an agent whose program is still closing its files it says
        that this is in progress (36), and the agent is gone once the program has ended.
        """
        asked = _ask("launchctl", "bootout", self.service)
        said = (asked.stderr.strip() or asked.stdout.strip()).splitlines()
        patience = STOP_SECONDS + 10 if asked.returncode in (0, 36) else 0
        deadline = time.monotonic() + patience
        while self.active():
            if time.monotonic() >= deadline:
                raise Failed(f"`launchctl bootout {self.service}` failed: "
                             f"{said[-1] if said else 'the agent is still loaded'}")
            time.sleep(POLL_SECONDS)

    def remove(self) -> None:
        self.unload()
        files.remove(self.path)

    def printed(self) -> str:
        """Where what the agent's role printed can be read: the log that the agent's file
        names for both of its streams."""
        return f"What it printed is in {paths.dirs().state / f'{self.role}.log'}."

    def notice(self) -> str:
        """Who is meant by the notice that macOS shows of a new entry for the server. It names the
        file of the program that launchd starts, and the server's is a Python. That of the recorder
        and of the icon is the application JobOS."""
        return (f"macOS can show a notice now that \"{Path(self.words()[0]).name}\" can run in the "
                "background: that is JobOS's server.")

    def notes(self, by_hand: bool) -> list[str]:
        """For the recorder: about which program macOS asks and, where the recorder uses the
        capture module of JobOS, the command that has it ask. With the module of a package, or
        with none, that command asks for nothing. All of it concerns the recorder as the agent
        starts it, now or at the next login, so it is said with `by_hand` too."""
        if self.role != "client":
            return []
        from jobos.client.recorder import modules

        said = ["Started this way the recorder runs as the application JobOS, and macOS asks its "
                "questions about recording about that application, not about the terminal."]
        # Settings that cannot be read count as settings without the key.
        settings = _wrote(paths.dirs().config / "recorder.json")
        if settings.get("capture", modules.AUTO) == modules.AUTO:
            said.append("`jobos client allow` has macOS ask them: for the microphone (choose "
                        "Allow), then for the screen (choose Open System Settings and turn JobOS "
                        "on in the list there), and once more when the first recording starts "
                        "(choose Allow).")
        return said


# -- Windows ---------------------------------------------------------------------------------

def _winreg():
    """The module for the registry, which only a Python on Windows has."""
    import winreg

    return winreg


def _windows_line(words: list[str]) -> str:
    """A command as one line that Windows takes apart into the same words again: a word with
    a blank in it stands in quotation marks, and a quotation mark is escaped."""
    return subprocess.list2cmdline(words)


def _detached(words: list[str]) -> subprocess.Popen:
    """Start a program that goes on when this one and its terminal are gone. Returns its
    process.

    It gets no console and none of this program's streams, as a program has none that
    Windows starts at login. So a role started here writes to its log file as it will then.
    """
    try:
        return subprocess.Popen(words, creationflags=DETACHED, close_fds=True,
                                cwd=str(Path.home()))
    except OSError as error:
        raise Failed(f"{words[0]} could not be started: {error}") from None


class _RunKey:
    """A value of the `Run` key in the account's part of the registry.

    Windows runs the value's command at each login and keeps no account of what became of it.
    So `off` ends the role itself, the way `jobos ROLE stop` does, and whether it was the
    value that started the role is read from what the role noted of itself.
    """

    def __init__(self, role: str) -> None:
        self.role = role
        suffix = _suffix()
        self.name = f"JobOS {role}{' ' + suffix if suffix else ''}"
        self.how = f'the value "{self.name}" of the registry key HKCU\\{RUN_KEY}'
        self.process = None     # of the role, once `install` has started it

    def words(self) -> list[str]:
        """The role through `pythonw.exe`, the Python that opens no console window."""
        return [str(Path(_python()).with_name("pythonw.exe")), *command(self.role)[1:]]

    def ready(self) -> None:
        pythonw = self.words()[0]
        if not os.path.exists(pythonw):
            raise Unsupported(
                f"There is no {pythonw}, which is what starts a program at login without a "
                f"console window. Start the {_NOUN[self.role]} by hand with: jobos "
                f"{_WORDS[self.role]} run")

    def value(self) -> str | None:
        """The command line the registry has for this entry; None when it has none."""
        winreg = _winreg()
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
                return str(winreg.QueryValueEx(key, self.name)[0])
        except FileNotFoundError:
            return None

    def exists(self) -> bool:
        return self.value() is not None

    installed = exists

    def is_off(self) -> bool:
        """Whether the person has switched the value off, so that Windows does not run it.

        Windows notes that in a value of the same name, whose first byte is odd then. Where there
        is none, or one of another form, nothing is known to keep the value from being run.
        """
        winreg = _winreg()
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, APPROVED_KEY) as key:
                noted, kind = winreg.QueryValueEx(key, self.name)
        except OSError:
            return False
        return kind == winreg.REG_BINARY and bool(noted) and noted[0] % 2 == 1

    def switched_off(self) -> str:
        """Where the person has switched the value off, the end of the sentence that says so,
        and otherwise nothing."""
        # Windows lists a value under the name that the program in it has, which is Python's.
        return ("it is switched off in Windows' settings, under Apps, Startup, where Windows "
                f"lists it as \"Python\". `jobos {self.role} autostart on` switches it on again."
                if self.is_off() else "")

    def switch_on(self) -> str:
        """Delete what Windows has noted of a value that is switched off, which switches it on
        again. Returns the sentence that says so, and nothing where it was not switched off.
        Raises `Failed` where the system refuses it."""
        if not self.is_off():
            return ""
        try:
            self.delete(APPROVED_KEY)
        except OSError as error:
            raise Failed(f"{self.how} is switched off in Windows' settings and could not be "
                         f"switched on: {error.strerror}. Switch it on there, under Apps, "
                         "Startup, where Windows lists it as \"Python\".") from None
        return ("Windows had it switched off in its settings, under Apps, Startup, and it is "
                "switched on again.")

    def delete(self, path: str) -> None:
        """Delete the value of this entry's name under a key of the account, if it is there."""
        winreg = _winreg()
        with contextlib.suppress(FileNotFoundError), \
                winreg.OpenKey(winreg.HKEY_CURRENT_USER, path, 0, winreg.KEY_SET_VALUE) as key:
            winreg.DeleteValue(key, self.name)

    def current(self) -> bool:
        return self.value() == _windows_line(self.words())

    def active(self) -> bool:
        """Whether the role that runs is one that this value started.

        What Windows starts at a login has no terminal, and a role without one notes the
        number of its process beside its log. A role that a person started in a terminal
        notes nothing. So the role is the value's when the value is there and the process
        that the role names as its own is the one that is noted.
        """
        if not self.exists():
            return False
        pid = told(self.role).get("pid")
        return (isinstance(pid, int)
                and pid == logfile.writer(paths.dirs().state / f"{self.role}.log"))

    def install(self, start: bool, active: bool) -> None:
        if active:
            # The role runs as the value before this one started it, with another command.
            self.stop()
        winreg = _winreg()
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, RUN_KEY) as key:
            winreg.SetValueEx(key, self.name, 0, winreg.REG_SZ, _windows_line(self.words()))
        if start:
            self.process = _detached(self.words())

    def alive(self) -> bool | None:
        """Whether the process that `install` started is alive. None where it started none."""
        return None if self.process is None else self.process.poll() is None

    def failed(self) -> bool | None:
        """What became of the last start. Windows does not tell, so this is never True. That there
        was one is known where a role without a terminal has noted itself beside its log."""
        log = paths.dirs().state / f"{self.role}.log"
        return None if logfile.writer(log) is None else False

    def remove(self) -> None:
        mine = self.active()
        self.delete(RUN_KEY)
        with contextlib.suppress(OSError):
            # Without the value above there is nothing left for this one to switch off, and `on`
            # deletes it before it installs the entry again. So it keeps no role from its end.
            self.delete(APPROVED_KEY)
        if mine:
            self.stop()

    def stop(self) -> None:
        """End the role of this installation, if it runs."""
        if self.role == "server":
            from jobos.server import running

            try:
                ended = running.stop(paths.dirs())
            except running.Refused as refused:
                raise Failed(str(refused)) from None
            if ended is False:
                raise Failed(f"the server did not end within {running.STOP_SECONDS} seconds")
            return
        if self.role == "icon":
            from jobos.client import icon

            if not icon.stop(paths.dirs()):
                raise Failed(f"the icon did not end within {icon.STOP_SECONDS} seconds")
            return
        # A recorder is asked only while one runs for this copy, and through the event of
        # its ring, so the recorder of another copy is not ended.
        if not runs("client"):
            return
        from jobos.client import cli, pairing
        from jobos.client.recorder import windows

        ring = pairing.recorder_root(paths.dirs())
        deadline = time.monotonic() + cli.STOP_SECONDS
        while windows.request_stop(ring):
            if time.monotonic() >= deadline:
                raise Failed(f"the recorder did not end within {cli.STOP_SECONDS} seconds")
            time.sleep(POLL_SECONDS)

    def printed(self) -> str:
        """Where what the value's role printed can be read: the log that a role without a
        terminal writes to in the place of its streams."""
        return f"What it printed is in {paths.dirs().state / f'{self.role}.log'}."

    def notes(self, by_hand: bool) -> list[str]:
        """Where the role's output goes. That is so of a role that the value started. With
        `by_hand` the role that runs is one that a person started in a terminal and that was
        left alone: it has that terminal's window and prints there, and nothing is noted."""
        if by_hand:
            return []
        log = paths.dirs().state / f"{self.role}.log"
        return [f"It runs without a window, and writes what it would print to {log}."]
