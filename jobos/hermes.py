"""`jobos hermes ...`: connect a Hermes agent to a job.

Hermes loads a plugin from the `plugins` directory of an agent's home. The JobOS plugin is a
directory of this package, `jobos/hermes_plugin`, written to stand alone there. Installing it
is copying that directory, its code and manifest and the skill it ships, giving the plugin the
settings it reads, and switching it on. The settings are the job, the file the running server
writes about itself, the server's address on this computer, and the file that holds the owner
token.

The plugin is switched on last, and one that was on is switched off and on again: the plugin
reads its settings when Hermes loads it, and a gateway that is running loads it when it is
switched on. What was written after that would wait for the next load. Switching a plugin on also
gives its tools to every platform for which Hermes keeps a list of toolsets. So one that is on
stays on where a person took its tools from a platform, and a gateway that is running has the
settings after its next start.

Hermes's own command is asked where the agent's home is, and it writes the settings, so both
are right for every way Hermes can be installed. This command therefore needs `hermes` on the
`PATH`, and it runs on the computer that runs the JobOS server, as the account that owns it.

Where there is no Hermes, `jobos setup` offers to install it by the line of its makers
(`INSTALL_LINES`).

`--evening` sets one more setting, the time of the daily pass in which the agent makes the
records of the job's meetings and of the day. The plugin makes the cron job for it when
Hermes next loads the plugin: a job gets its toolsets where it is made, and Hermes's command
line has no way to give a job the plugin's tools alone. `--deliver` sets where Hermes sends the
message with which a pass ends, and `--deliver off` that it sends none. `--evening-screens off` has
the pass work without what stood on the recorded screens, which the plugin then keeps from it.

The same place gets the record of each meeting a few minutes after its end, where `--records` is on.
What is said and asked about these records is in `jobos.hermes_records`, and so is the look at
whether Hermes knows the place. Where `--replies` is on, it also gets the replies that the agent
drafts to what colleagues ask in the work chats (`jobos.hermes_replies`).

JobOS keeps a list of the agents that it was installed for, `agents.json` beside its settings:
the plugin's files are copies, and an update of JobOS finds through it the agents whose copies
have to be made anew. `jobos hermes remove` takes JobOS out of an agent again, and the agent off
the list.
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import json
import os
import shutil
import subprocess
import sys
from pathlib import Path
from typing import NamedTuple

from jobos import app_control, autostart, files, hermes_plugin, paths, programs, talk
from jobos.own_files import SCREENS, is_link, picture_dirs, pictures
from jobos.server import run, running, which_job
from jobos.server.store import Store, StoreError

GUIDE = "https://hermes-agent.nousresearch.com/docs/getting-started/installation"
"""Hermes's own page on how it is installed."""

INSTALL_LINES = {
    "": "curl -fsSL https://hermesagent.com/install.sh | bash -s -- --non-interactive",
    "win32": "& ([scriptblock]::Create((irm https://hermesagent.com/install.ps1))) "
             "-NonInteractive",
    "app": "Add-AppxPackage -AppInstallerFile "
           "https://hermes-assets.nousresearch.com/releases/win32/stable/stable.appinstaller"}
"""What installs Hermes Agent on Linux and macOS, and in PowerShell: the lines that `GUIDE` gave on
December 30, 2026, with the option by which that page has the installer leave out what asks
something. Without it the installer goes on to Hermes's own setup, which asks for a provider before
`jobos hermes sign-in` can, and for a gateway that starts at login. `app` installs the application
of the same makers (`takes_the_app`), from the file that `GUIDE` has a person download and open."""

TAKES = {"": 3500, "app": 4600}
"""What Hermes Agent takes on the disk, in millions of bytes: version 1.1.2 on Debian 13, with the
browser and the programs that its installer brings, and its application on Windows 11."""

APP_FETCHES = 1800
"""What Windows fetches for that application, in millions of bytes."""

PLUGIN = "jobos"
"""The plugin's name in Hermes, as its manifest gives it, and the name of its tools' toolset."""

ENTRY = f"plugins.entries.{PLUGIN}"
"""Where an agent's settings hold what belongs to the plugin."""

NOT_KEPT = frozenset({"true", "false", "yes", "no", "on", "off", "null", "none", "nil", "nan",
                      "inf", "infinity"})
"""Short names that `hermes config set` might store as something other than text. Hermes
Agent 1.1.0 was seen to store `off` and `no` as false, `on` as true and `none` as nothing.
The other words are of the same kind and are here to be safe: a name that is written in
quotes is read rightly whether or not Hermes would have changed it."""

TAKES_LONG = "JobOS sets this in Hermes now. That can take two minutes."
"""Said once a person has answered a question of the install. Each setting is a start of Hermes, of
which one takes 4 to 20 seconds on Windows, and there are about twelve."""

EVENING = "18:30"
"""When the daily pass comes after a yes to the question about the records, and in the command that
sets one. `--evening` takes any other time."""

SENDS_NONE = "local"
"""The delivery with which Hermes writes the answer of a run to its file and sends it to nobody.
`--deliver off` is kept as this word and not as the empty text: the setting is empty where nobody
has said anything, and a job then keeps the delivery that it has."""

NOT_OFF = frozenset({"none", "no", "false", "null", "nil", "0"})
"""What a person can write in the place of `--deliver off`. It is refused, because Hermes takes none
of it so. `hermes config set` keeps `none` and `null` as nothing, `no` and `false` as false and `0`
as a number. The plugin reads each of these as an empty setting, so the job keeps the delivery that
it has, and its messages go on. `nil` stays a text. Hermes knows no such target: it sends nothing,
and notes every run as one that it could not deliver."""


def add_parser(commands: argparse._SubParsersAction) -> None:
    hermes = commands.add_parser("hermes", help="connect a Hermes agent to a job")
    actions = hermes.add_subparsers(dest="action", metavar="ACTION", required=True)

    install = actions.add_parser(
        "install", help="give a Hermes agent the tools that look into one job's recordings")
    install.add_argument("job", help="the job the agent works for")
    install.add_argument("--profile", metavar="NAME",
                         help="the agent, as `hermes -p NAME` selects it (default: the agent "
                              "that `hermes` uses when none is named)")
    install.add_argument("--evening", metavar="HH:MM|off",
                         help="have the agent make the records of the job's meetings and of "
                              "the day every day at this time, or `off` for no such daily "
                              "pass (default: as it was set before, and off at first)")
    install.add_argument("--evening-screens", metavar="on|off",
                         help="with `off` the daily pass does not read what stood on the recorded "
                              "screens, and writes the day from the times of the recordings and "
                              "the meetings; a chat has the screens in either case (default: as "
                              "it was set before, and on at first)")
    install.add_argument("--records", metavar="on|off",
                         help="have the agent write the record of each meeting a few minutes after "
                              "its end, a run of its model each time, and send it to the target of "
                              "`--deliver` (default: as it was set before; at first a target turns "
                              "it on, and a terminal is asked where none is named)")
    install.add_argument("--replies", metavar="TARGET|on|here|bot|off",
                         help="have the agent draft a reply a few minutes after somebody asks the "
                              "person something in a chat that JobOS reads, a run of its model for "
                              "each look at a chat: it is sent to the target, a chat of a "
                              "messenger such as telegram or telegram:123456, with `on` to the one "
                              "from before or else to that of `--deliver`, with `here` the "
                              "computer that reads the chats says that it is ready, with `bot` the "
                              "job's own bot in Telegram has it (`jobos server bot connect`), and "
                              "`off` ends it (default: as it was set before, and off at first)")
    install.add_argument("--deliver", metavar="TARGET|off",
                         help="have the records sent as messages, that of a meeting after its end "
                              "and the day's when a daily pass is done, and the replies where they "
                              "are on without a target of their own, to a target as `hermes cron "
                              "create --deliver` takes it, such as telegram, telegram:123456 or "
                              "inbox, or `off` to send none (default: as it was set before, and "
                              "none at first)")
    install.set_defaults(run=_install)

    status = actions.add_parser(
        "status", help="say whether an agent has JobOS, what comes from it by itself, and why "
                       "something does not come")
    status.add_argument("--profile", metavar="NAME",
                        help="the agent, as `hermes -p NAME` selects it (default: every agent "
                             "that JobOS was installed for)")
    status.set_defaults(run=_status)

    remove = actions.add_parser("remove", help="take JobOS out of a Hermes agent again")
    remove.add_argument("--profile", metavar="NAME",
                        help="the agent, as `hermes -p NAME` selects it (default: the agent "
                             "that `hermes` uses when none is named)")
    remove.set_defaults(run=_remove)

    from jobos import accounts      # which imports this module
    accounts.add_parsers(actions)


def agents_file(dirs: paths.Dirs) -> Path:
    """The list of the agents that JobOS was installed for."""
    return dirs.config / "agents.json"


def known_agents(dirs: paths.Dirs) -> list[dict]:
    """The agents that JobOS was installed for, the one that was installed last at the end.

    Each has `home`, the directory that Hermes named as the agent's; `profile`, the name that
    the agent was installed under, or None for the one that `hermes` uses when none is named;
    and `job`, the short name of the job that it works for. A list that is missing or cannot be
    read is an empty one, and an entry of it that is not of this form is left out.
    """
    try:
        listed = files.read_json(agents_file(dirs))
    except OSError:
        return []
    return [{key: entry[key] for key in ("home", "profile", "job")}
            for entry in (listed if isinstance(listed, list) else []) if _is_agent(entry)]


def _is_agent(entry: object) -> bool:
    """Whether an entry of the list names an agent. One that says nothing of a profile does
    not: the default agent is named by a None, and an entry that lost its name would be taken
    for it. The plugin's files are written below `home`, so that is a whole path."""
    return (isinstance(entry, dict) and {"home", "profile", "job"} <= entry.keys()
            and isinstance(entry["home"], str) and Path(entry["home"]).is_absolute()
            and isinstance(entry["job"], str)
            and (entry["profile"] is None
                 or isinstance(entry["profile"], str) and entry["profile"] != ""))


def _same(one: Path | str, other: Path | str) -> bool:
    """Whether two paths name one directory, which they can do in two spellings."""
    try:
        return os.path.samefile(one, other)
    except OSError:         # one of them is gone, and only the spelling is left to compare
        return Path(one) == Path(other)


def _others(dirs: paths.Dirs, home: Path | str) -> list[dict]:
    """The agents of the list but for the one with this home."""
    return [agent for agent in known_agents(dirs) if not _same(agent["home"], home)]


def _take_off(dirs: paths.Dirs, home: Path | str) -> None:
    """Take the agent with this home off the list. Where it is not on it, nothing is written."""
    others = _others(dirs, home)
    if len(others) < len(known_agents(dirs)):
        files.write_json(agents_file(dirs), others)


def by_hand(profile: str | None, words: str) -> str:
    """A command of Hermes for the agent of this profile, as a person writes it."""
    return f"hermes {f'-p {profile} ' if profile else ''}{words}"


def its_own(job: str) -> list[str]:
    """The two commands that give a job an agent of its own, which has the job's short name."""
    return [by_hand(None, f"profile create {job}"), f"jobos hermes install {job} --profile {job}"]


def gives(dirs: paths.Dirs, job: str) -> list[str]:
    """The commands that give a job to a Hermes agent, one after the other: to the one that has it,
    or else to the one that `hermes` uses when none is named. An agent works for one job. So where
    that one works for another job, it is left there and this job gets one of its own."""
    known = known_agents(dirs)
    has = next((agent for agent in reversed(known) if agent["job"] == job), None)
    if has is None and any(agent["profile"] in (None, "default") and Path(agent["home"]).is_dir()
                           for agent in known):
        return its_own(job)
    named = f" --profile {has['profile']}" if has and has["profile"] else ""
    return [f"jobos hermes install {job}{named}"]


def in_a_row(commands: list[str]) -> str:
    """These commands behind a colon. Two stand between backticks, so that a terminal breaks neither
    of them where a row ends (`jobos.rows`). One alone is known there for a command."""
    return ", and then ".join(f"`{one}`" for one in commands) if commands[1:] else commands[0]


LAUNCHED = Path("~/Library/LaunchAgents/ai.hermes.gateway.plist")
"""What Hermes writes on macOS where it installs its gateway, for macOS to start it at login."""


def brings_gateway(system: str = sys.platform) -> str:
    """The words behind `hermes -p default` that have its gateway run, now and after each login.
    `gateway install` also starts one that is installed and was stopped. On macOS it answers that
    this one is installed, and does no more."""
    there = system == "darwin" and LAUNCHED.expanduser().is_file()
    return "gateway start" if there else "gateway install"


UNITS = Path("/etc/systemd/system")
"""Where the units of the whole computer are. Hermes can put its gateway's there as well."""


def in_its_terminal(system: str = sys.platform) -> str:
    """What is said behind `gateway restart` where Hermes has no service for its gateway. The
    command does not come back then: it is the gateway from there on, and whoever closes its
    terminal ends it. On Windows Hermes starts the gateway apart from the terminal in every case.
    This is from the code of Hermes Agent 1.1.2. Nothing is said where there is a service."""
    if system == "win32" or system == "darwin" and LAUNCHED.expanduser().is_file():
        return ""
    if system != "darwin" and any(
            next(place.glob("hermes-gateway*.service"), None)
            for place in (autostart._config_home() / "systemd" / "user", UNITS)):
        return ""
    return ", in a terminal that has to stay open"


def gateway_restart(agent: dict) -> str:
    """The command after which a gateway has the plugin's files of this agent as they are now,
    as the end of a sentence. Hermes runs one gateway for all agents, as the default one. A
    restart in the name of another agent only connects that agent again, and the gateway keeps
    the plugin that it loaded. An agent can have a gateway of its own, which its name restarts."""
    command = f"`{by_hand('default', 'gateway restart')}`"
    if agent["profile"] not in (None, "default"):
        command += (", or, where this agent has a gateway of its own, after "
                    f"`{by_hand(agent['profile'], 'gateway restart')}`")
    return command + in_its_terminal()


class HermesFailed(Exception):
    """A call of `hermes` that did not end well. `output` is all that it printed: the words that
    tell one failure from another need not stand in the last line, which is what is said."""

    def __init__(self, words: tuple[str, ...], said: str, output: str = ""):
        super().__init__(f"`hermes {' '.join(words)}` failed: {said or 'it said nothing'}")
        self.output = output


def program() -> list[str] | None:
    """The `hermes` command of this computer, or None where there is none.

    It is looked for on the `PATH` first, and then where Hermes's installers put it. A server that
    is started at login has a short `PATH`, without the directories of the person, and a terminal
    that was open while Hermes was installed can lack the new one."""
    places = [Path.home() / ".local/bin"]
    if files.WINDOWS and os.environ.get("LOCALAPPDATA"):
        places.append(Path(os.environ["LOCALAPPDATA"], "hermes", "bin"))
    found = (programs.which("hermes")
             or programs.which("hermes", os.pathsep.join(map(str, places))))
    return [found] if found else None


def takes_the_app(system: str) -> bool:
    """Whether the application of Hermes's makers is installed in the place of their script. Smart
    App Control refuses the Python that the script brings. No setting has the script take another
    one, because Hermes names the Python of its agent by a checksum. The package of the application
    is signed with everything in it."""
    return system == "win32" and app_control.state() == app_control.ON


def installer(system: str) -> tuple[str, list[str]]:
    """The line that installs Hermes Agent on a system, and the command that runs it."""
    if system == "win32":
        line = INSTALL_LINES["app" if takes_the_app(system) else "win32"]
        return line, [programs.find("powershell") or "powershell", "-NoProfile", "-Command", line]
    # The line itself needs bash, which waits at a Ctrl-C until the installer has ended.
    return INSTALL_LINES[""], ["bash", "-c", INSTALL_LINES[""]]


def lacking(system: str) -> list[str]:
    """What the installer of Hermes needs and would not find on this computer. It ends where `git`
    or `curl` is missing. On Windows it brings a Git of its own.

    A Mac has a `git` also without Apple's command line tools. That one opens a window of Apple's
    that offers them, so none is started here to find out. Where Homebrew is there, the installer
    has it install Git."""
    if system == "win32":
        return []
    missing = [name for name in ("git", "curl") if shutil.which(name) is None]
    if system == "darwin" and shutil.which("git") == "/usr/bin/git" and not shutil.which("brew"):
        from jobos.client.recorder import macos_build

        if not macos_build._has_tools():
            missing.append("git")
    return missing


def what_brings(missing: list[str], system: str, again: bool = False) -> str:
    """The line that installs what `lacking` found missing. Empty where JobOS knows none. Where
    `apt` installs it, `again` is what it is for `needs.one_line`."""
    if system == "darwin":
        return "xcode-select --install"
    if not shutil.which("apt"):
        return ""
    from jobos.client.recorder import needs

    return needs.one_line([needs.Need(name, False, packages=(name,)) for name in missing],
                          system, again)


HEARS = 0.2
"""How many seconds a Ctrl-C can stay unheard while a program has the terminal."""


def in_terminal(command: list[str]) -> int:
    """Run a program with the terminal of this command, and return its status. What it shows and
    what is typed is between it and the person. A Ctrl-C is meant for the program, which has it from
    the terminal itself and can have something to take back. A second one ends it."""
    try:
        child = subprocess.Popen(command, **programs.of_the_person())
    except OSError as error:
        # On Windows the error says that a file was not found, and not which one.
        print(f"jobos: {command[0]} cannot be started: {error.strerror or error}", file=sys.stderr)
        return 1
    for _ in range(2):
        with contextlib.suppress(KeyboardInterrupt):
            while child.poll() is None:
                # On Windows Python hears no Ctrl-C while it waits without an end.
                with contextlib.suppress(subprocess.TimeoutExpired):
                    child.wait(HEARS)
            return child.returncode
    talk.end_gently(child)
    return child.returncode


class Hermes:
    """The `hermes` command, speaking for one agent."""

    def __init__(self, command: list[str], profile: str | None = None):
        self.command = command + (["-p", profile] if profile else [])

    def ask(self, *words: str, seconds: float = 180) -> str:
        """What the command prints. Raises `HermesFailed` when it ends with an error, and when it
        has not ended after so many `seconds`."""
        try:
            # Hermes writes UTF-8 on every system. Python would read a pipe on Windows in a code
            # page, which has not every letter that the name of a home can have.
            done = subprocess.run(self.command + list(words), capture_output=True,
                                  encoding="utf-8", errors="replace",
                                  stdin=subprocess.DEVNULL, timeout=seconds,
                                  **programs.of_the_person())
        except (OSError, subprocess.TimeoutExpired) as error:
            raise HermesFailed(words, str(error)) from None
        if done.returncode != 0:
            said = (done.stderr.strip() or done.stdout.strip()).splitlines()
            raise HermesFailed(words, said[-1] if said else "", done.stdout + done.stderr)
        return done.stdout

    def home(self) -> Path:
        """The agent's home: the directory of its `config.yaml`.

        Only a whole path to a file of that name is taken for the answer. Anything else the
        command may print, a notice before it for one, would otherwise name a directory that
        the plugin is then copied into.
        """
        said = [line.strip() for line in self.ask("config", "path").splitlines() if line.strip()]
        named = [Path(line) for line in said
                 if Path(line).is_absolute() and Path(line).name == "config.yaml"]
        if not named:
            raise HermesFailed(("config", "path"),
                               f"it named no config.yaml: {said[-1] if said else 'nothing'}")
        return named[-1].parent

    def setting(self, key: str) -> object:
        """A setting of the agent, or None where it is not set."""
        words = ("config", "get", key, "--json")
        try:
            said = self.ask(*words)
        except HermesFailed as error:
            if NOT_SET in error.output:
                return None
            raise
        last = said.strip().split("\n")[-1]     # a notice can stand before the answer
        try:
            return json.loads(last)
        except ValueError:
            raise HermesFailed(words, f"it did not answer with JSON: {last}") from None

    def has_on(self, plugin: str) -> bool:
        """Whether a plugin is switched on in the agent. Hermes goes by two lists of the agent's
        settings: `enabled` has to name the plugin, and `disabled`, which counts for more, must
        not. A setting that is no list names nothing to it."""
        def named(key: str) -> bool:
            plugins = self.setting(f"plugins.{key}")
            return isinstance(plugins, list) and plugin in plugins

        return named("enabled") and not named("disabled")

    def platforms_without(self, toolset: str) -> list[str] | None:
        """The platforms that have a list of toolsets of their own, and not this one on it. None
        where the agent's settings do not say so for certain: Hermes reads a text for a list as
        one in some cases, and nothing here guesses in which."""
        try:
            platforms = self.setting("platform_toolsets")
        except HermesFailed:
            return None
        if platforms is None:
            return []
        if not isinstance(platforms, dict) \
                or not all(isinstance(toolsets, list) for toolsets in platforms.values()):
            return None
        return [name for name, toolsets in platforms.items() if toolset not in toolsets]

    def take_away(self, *words: str, none: str) -> bool:
        """Have the command take something away. False where there is nothing of the kind,
        which Hermes calls an error: `none` is what it says then."""
        try:
            self.ask(*words)
        except HermesFailed as error:
            if none in error.output:
                return False
            raise
        return True


NOT_SET = "Config key not set"
"""What `hermes config get` and `hermes config unset` say of a setting that is not there."""


def settings(dirs: paths.Dirs, job: str) -> dict[str, str]:
    """What the plugin is told: the job, where the server answers on this computer, the
    file that holds the owner token, and the file a running server writes about itself. The
    owner is served on loopback only, whatever other address the server listens on.

    The port in `server` is the one the server's settings name now. The server can be
    started on another later, so the plugin reads where it listens from the state file and
    falls back on `server` only where it is given no such file. Of a settings file that the
    server refuses, the standard error says what was left out (`run.command_settings`)."""
    run.owner_token(dirs)       # made on first use, so that the file is there to be read
    listen = run.command_settings(dirs).get("listen") or run.DEFAULT_LISTEN
    return {"job": job, "server": f"http://127.0.0.1:{run.parse_listen(listen)[1]}",
            **own_files(dirs)}


def own_files(dirs: paths.Dirs) -> dict[str, str]:
    """The two settings of the plugin that name files of this JobOS. They tell its agents from
    those of a second JobOS on the same account."""
    return {"token_file": str(dirs.config / "owner-token"),
            "state_file": str(running.state_file(dirs))}


def as_text(job: str) -> str:
    """A job's short name as `hermes config set` is handed it, so that Hermes keeps it as
    text.

    That command stores a value that reads as a number or a switch as one: `007` as the
    number 7, `1e5` as 100000.0, `off` as false. An agent of such a job would then work for
    no job or for another. A value in double quotes is stored as that text with its quotes,
    and the plugin takes one pair of quotes off. So a short name that begins with a digit or
    is one of `NOT_KEPT` is written in quotes. Every other one is written as it is, so that
    a person who reads the agent's settings sees the name plainly.
    """
    return f'"{job}"' if job[:1].isdigit() or job in NOT_KEPT else job


def plugin_files(top: Path) -> dict[str, Path]:
    """The plugin's files in the directory `top`, each by its place below it: the `.py` and
    `.yaml` files of the directory itself, and the `SKILL.md` of each directory under
    `skills`. Whatever else is there is not the plugin's."""
    found = {path.name: path for path in top.iterdir()
             if path.suffix in (".py", ".yaml") and path.is_file()}
    for path in top.glob("skills/*/SKILL.md"):
        if path.is_file():
            found[f"skills/{path.parent.name}/SKILL.md"] = path
    return found


def copy_plugin(home: Path) -> Path:
    """Put the plugin's files into the agent's `plugins` directory, replacing an older copy.

    What an older copy had and this one has not is removed, among the files that this would
    itself have written. Everything else in the directory is left as it is: what Python
    keeps there, and what the person put there."""
    source = Path(hermes_plugin.__file__).parent
    target = home / "plugins" / PLUGIN
    target.mkdir(parents=True, exist_ok=True)
    wanted = plugin_files(source)
    for name, old in plugin_files(target).items():
        if name not in wanted:
            files.remove(old)       # a file an older version of the plugin had
    for name, path in sorted(wanted.items()):
        files.write_atomic(target / name, path.read_bytes())
    return target


def refresh(dirs: paths.Dirs, agent: dict) -> str:
    """Give an agent of the list the plugin's files that this JobOS has, and return the
    sentence to print about it. No setting is written and `hermes` is not asked.

    An agent whose home is gone is taken off the list, and the sentence names it. Raises
    `OSError` where the files cannot be written, or this account cannot look into the agent, and it
    then stays on the list.
    """
    home = Path(agent["home"])
    if why := shut(agent):
        raise PermissionError(errno.EACCES, why, str(home))
    if not home.is_dir():
        _take_off(dirs, home)
        return _gone(home)
    copy_plugin(home)
    return (f"The Hermes agent at {home} has the plugin of this JobOS. A gateway that is running "
            f"has it after {gateway_restart(agent)}. A chat that goes on keeps what it was told "
            "when it began, until you write `/new` in it.")


class Removed(NamedTuple):
    """What `remove` did and what it left to do, each as sentences for a person. An agent of
    which something is left stays on the list, and the next `remove` goes on with it."""
    done: list[str]
    left: list[str]


def remove(dirs: paths.Dirs, agent: dict) -> Removed:
    """Take JobOS out of an agent: its plugin is switched off, the plugin's lines go out of the
    agent's settings, the daily job is removed and those for the record of a meeting or a reply,
    with what Hermes has saved of their answers, and then the plugin's files. An agent that has
    nothing left of it is taken off the list. Prints nothing, and what fails is told in `left`.

    First it looks whose agent this is. One whose settings name the files of another JobOS keeps
    everything and is taken off this JobOS's list. Where that cannot be told, or this account
    cannot look into the agent, nothing is removed.

    Hermes switches off only a plugin that it finds, so the files stay while the plugin is on.
    Without the `hermes` command they go, and what only Hermes can take out is left. The pictures
    that the agent looked at go or stay with the files.
    """
    home = Path(agent["home"])
    if why := shut(agent):
        return Removed([], [f"Nothing was removed from the Hermes agent at {home}, because the "
                            f"plugin cannot be looked for there: {why}."])
    if not home.is_dir():
        return _ended(dirs, home, [_gone(home)], [])
    target = home / "plugins" / PLUGIN
    command = program()
    if command is None:
        done, is_off = [], True
        left = ["The `hermes` command was not found. So the plugin's lines are still in "
                f"{home / 'config.yaml'}, and the daily job `{hermes_plugin.evening.NAME}` is "
                "still there if the agent had one."]
        left += [_stays(home, job, what) + "." for skills, what in ITS_JOBS
                 for job in hermes_plugin.following.waiting(home, skills)]
    else:
        hermes, nothing = Hermes(command, _name(agent)), "Nothing was removed from"
        try:
            speaks_for = hermes.home()
            if not _same(speaks_for, home):
                return Removed([], [f"{nothing} the Hermes agent at {home}: `hermes -p "
                                    f"{_name(agent)}` speaks for the one at {speaks_for}."])
            other = _file_of_another(dirs, hermes.setting(f"{ENTRY}.settings"))
            if other:
                return _ended(dirs, home, [
                    f"The Hermes agent at {home} works for another JobOS: its settings name "
                    f"{other}. {nothing} it."], [])
            if not (target / "plugin.yaml").is_file() \
                    and PLUGIN in (hermes.setting("plugins.enabled") or ()):
                copy_plugin(home)       # the files went before, when `hermes` was not found
        except (HermesFailed, OSError) as error:
            return Removed([], [f"{nothing} the Hermes agent at {home}: {error}"])
        done, left, is_off = _out_of_hermes(hermes, agent)
    gone, still = _remove_answers(home)
    done, left = [*done, *gone], [*left, *still]
    if is_off:
        try:
            removed, stays = _remove_files(target)
        except OSError as error:
            left.append(f"Files of the plugin are still in {target}: {error}")
        else:
            if removed:
                done.append(f"The plugin's files are removed from {target}.")
            if stays:
                done.append("What JobOS did not put there stays: "
                            f"{', '.join(str(path) for path in stays)}.")
            gone, still = _remove_pictures(agent)
            done, left = [*done, *gone], [*left, *still]
    return _ended(dirs, home, done, left)


def plugin_in(agent: dict) -> Path:
    """The file by which the plugin is known in an agent."""
    return Path(agent["home"]) / "plugins" / PLUGIN / "plugin.yaml"


def shut(agent: dict) -> str:
    """Why this account cannot look for the plugin in an agent. Empty where it can. Some versions
    of Python take what cannot be looked for as not there (`Path.is_dir`)."""
    try:
        os.stat(plugin_in(agent))
    except (FileNotFoundError, NotADirectoryError):
        return ""
    except OSError as error:
        return (error.strerror or str(error)).rstrip(".")
    return ""


def temporary_of(agent: dict) -> Path:
    """The temporary directory of an agent's tools, in which the plugin writes its pictures. Hermes
    gives them this one below the agent's home, unless the system or whoever started the agent had
    set one."""
    return Path(agent["home"]) / "cache" / "scratch"


def link_to_pictures(agent: dict) -> str:
    """The link between an agent's home and the directory of its pictures behind which that one is,
    or can be. Empty where there is none, and where nothing is there. Nothing is changed behind a
    link. Where the home itself is, is how the person has laid out the disk."""
    top = temporary_of(agent) / SCREENS
    link = next((str(one) for one in (top.parent.parent, top.parent, top) if is_link(one)), "")
    return link if os.path.isdir(top) else ""


def pictures_behind_a_link(agent: dict) -> list[str]:
    """What there is to say of an agent's pictures behind such a link."""
    link = link_to_pictures(agent)
    return [f"{link} is a link to {os.path.realpath(link)}. Pictures of the recorded screen that "
            f"the Hermes agent at {agent['home']} looked at can be there, and stay."
            ] if link else []


def _remove_pictures(agent: dict) -> tuple[list[str], list[str]]:
    """Remove the pictures of the recorded screen that an agent looked at, and what is empty then
    of the directories that the plugin has made for them. Once the agent is off JobOS's list nothing
    else finds them. Returns what was done and what is left, as sentences."""
    behind = pictures_behind_a_link(agent)
    if behind:
        return behind, []
    temporary, left, places = temporary_of(agent), [], {}
    directories = picture_dirs(temporary)
    for path in pictures(temporary):
        try:
            if files.remove(path):
                places[str(path.parent)] = None
        except OSError as error:
            left.append(f"A picture that an agent looked at is still there: {path}: "
                        f"{error.strerror or error}")
    for directory in directories:
        with contextlib.suppress(OSError):      # which the system raises where something is in it
            os.rmdir(directory)
    return ([f"The pictures that an agent looked at are removed from {_in_words([*places])}."]
            if places else []), left


ITS_JOBS = ((hermes_plugin.following.SKILLS, "to write the record of a meeting"),
            (hermes_plugin.tasks.SKILLS, "to draft a reply"))
"""The skills of the jobs that the plugin makes for one run each, and what such a job is for."""


def _stays(home: Path, job: str, what: str) -> str:
    """That such a job is still there, as the beginning of a sentence."""
    return f"The job `{job}` of the Hermes agent at {home}, made {what}, is still there"


def _out_of_hermes(hermes: Hermes, agent: dict) -> tuple[list[str], list[str], bool]:
    """Take out what only Hermes can: the plugin's switch, its lines in the settings, its daily
    job, and its jobs for one run each (`ITS_JOBS`), with what Hermes has saved of their answers.
    Returns what was done, what is left, and whether the plugin is off. Each step is taken whatever
    came of the one before it.

    The plugin is switched off before its job is removed. Hermes can load a plugin once more
    while it switches it off, and this one makes the daily job where a time is set and the job is
    missing. A gateway that is running can have the plugin loaded still.
    """
    home, job, following = (Path(agent["home"]), hermes_plugin.evening.NAME,
                            hermes_plugin.following)
    settings_file = home / "config.yaml"
    gateways = _noted_gateways(agent)
    restarts = " and ".join(f"`{by_hand(name, 'gateway restart')}`" for name in gateways)
    stays = "" if _ends_by_itself(gateways.get("default", {})) else (
        " JobOS ends no gateway, also none that it had started for the records, because a "
        "messenger can hang on it. Where you need it for nothing else, "
        f"`{by_hand('default', 'gateway stop')}` ends it, and "
        f"`{by_hand('default', 'gateway uninstall')}` ends its start at login.")
    steps = (
        (("plugins", "disable", PLUGIN), "No plugin named",
         f"The JobOS plugin is switched off in the Hermes agent at {home}, which Hermes notes "
         f"under `plugins.disabled` in {settings_file}. "
         + ("A gateway that is running drops the JobOS tools at once, and a session that is "
            "started from now on has none. A gateway that still answers with them has none after "
            f"{restarts}{in_its_terminal()}.{stays}"
            if restarts else
            "A session or a gateway that is started from now on has none of the JobOS tools."),
         f"The JobOS plugin is still switched on in the Hermes agent at {home}, and its files "
         "stay until it is off"),
        (("config", "unset", ENTRY), NOT_SET,
         f"The plugin's settings are out of {settings_file}.",
         f"The plugin's settings are still in {settings_file}"),
        (("cron", "remove", job), f"'{job}' not found",
         f"The daily job `{job}` of the Hermes agent at {home} is removed, and with it the "
         "answers that Hermes had saved of its runs. This changes none of the records that it "
         "made.",
         f"The daily job `{job}` of the Hermes agent at {home} is still there"))
    done, left, is_off = [], [], True
    for words, none, gone, still in steps:
        try:
            if hermes.take_away(*words, none=none):
                done.append(gone)
        except HermesFailed as error:
            left.append(f"{still}: {error}")
            is_off = is_off and words[0] != "plugins"
    # Hermes ends the run of a job that is removed, so one in work stays. The plugin is off by now
    # and makes no other.
    for skills, what in ITS_JOBS:
        ran = waited = 0
        for made in following.made(home, skills):
            job = str(made.get("id"))
            if following.is_at_work(made):
                later = by_hand(_name(agent), f"cron remove {job}")
                done.append(f"A run {what} is at work in the Hermes agent at {home}, so its job "
                            f"stays. Once it has ended, `{later}` removes it with what Hermes "
                            "saves of its answer.")
                continue
            try:
                gone = hermes.take_away("cron", "remove", job, none=f"'{job}' not found")
            except HermesFailed as error:
                left.append(f"{_stays(home, job, what)}: {error}")
                continue
            if made.get("state") in following.OVER or made.get("last_run_at"):
                ran += gone
            else:
                waited += gone
        if waited:
            done.append(f"{waited} job{'' if waited == 1 else 's'} of the Hermes agent at {home} "
                        f"that {'was' if waited == 1 else 'were'} {what} "
                        f"{'is' if waited == 1 else 'are'} removed. "
                        f"{'It' if waited == 1 else 'They'} had not begun.")
        if ran:
            done.append(f"{ran} job{'' if ran == 1 else 's'} of the Hermes agent at {home} that "
                        f"had run {what} {'is' if ran == 1 else 'are'} removed, and with "
                        f"{'it' if ran == 1 else 'them'} what Hermes had saved of "
                        f"{'its answer' if ran == 1 else 'their answers'}.")
    return done, left, is_off


def _remove_answers(home: Path) -> tuple[list[str], list[str]]:
    """Remove what Hermes has saved of runs whose jobs it has taken off its list since. Returns
    what was done and what is left."""
    where = home / hermes_plugin.saved.WHERE
    try:
        files_of_runs = hermes_plugin.saved.answers(home)
        hermes_plugin.saved.drop(files_of_runs)
    except OSError as error:
        return [], [f"What Hermes had saved of runs for JobOS is still in {where}: {error}"]
    count = len(files_of_runs)
    return ([f"What Hermes had saved of {count} earlier run{'' if count == 1 else 's'} for JobOS "
             f"is removed from {where}."] if count else []), []


def _gateways(agent: dict) -> dict[str, int]:
    """The names of the agents whose gateway runs and can have the plugin of this one loaded, with
    the number of its process: the agent itself, and the one without a name, which Hermes runs one
    for all agents as. The command that restarts a gateway starts one where none runs, and goes on
    as that one."""
    return {name: noted["pid"] for name, noted in _noted_gateways(agent).items()}


def _noted_gateways(agent: dict) -> dict[str, dict]:
    """The same with what Hermes has noted of each."""
    home = Path(agent["home"])
    root = home.parent.parent if home.parent.name == "profiles" else home
    return {name: noted for name, at in {"default": root, _name(agent): home}.items()
            if (noted := _gateway(at))}


def looks_at_jobs(home: Path) -> bool:
    """Whether a scheduler of Hermes looks at the jobs of the agent with this home. What it wrote
    last stays young for some minutes after its end (`has_scheduler`), and names the process that
    wrote it. An older Hermes names none."""
    if not hermes_plugin.following.has_scheduler(home):
        return False
    with contextlib.suppress(OSError, ValueError, IndexError):
        beat = (home / "cron" / "ticker_heartbeat").read_text(encoding="utf-8")
        return running.alive(int(beat.split()[1]))
    return True


def runs_in_background(agent: dict) -> bool:
    """Whether Hermes looks at the scheduled jobs of this agent, and is there to stay. Nobody can
    say so where no gateway is noted: Hermes's desktop application looks at them too, for as long as
    it is open."""
    return looks_at_jobs(Path(agent["home"])) and not all(
        map(_ends_by_itself, _noted_gateways(agent).values()))


def _ends_by_itself(noted: dict) -> bool:
    """Whether this gateway does not stay. For a chat Hermes starts one where none runs, which
    looks at the scheduled jobs too. It ends after a while, or with the session of the person, and
    nothing starts it again but another chat. The same holds where none is noted."""
    return not noted or "--idle-exit" in (noted.get("argv") or ())


def _gateway(home: Path) -> dict:
    """What Hermes has noted of the gateway that runs in the name of the agent with this home: its
    number as `pid`, and as `argv` the words with which it was started. Empty where none runs.
    Hermes is not asked for it.

    A gateway has its number in `gateway.pid`, and removes that file when it ends. One that the
    system's service manager runs can have it in `gateway_state.json` alone, which stays and says
    then how the gateway ended. With the number Hermes notes when the process started, on Linux as
    the system counts it: the number can be another program's by now."""
    from jobos.client.recorder import supervisor

    for name, ended in (("gateway.pid", ()),
                        ("gateway_state.json", (None, "stopped", "startup_failed"))):
        try:
            noted = files.read_json(home / name)
        except OSError:
            continue
        noted = noted if isinstance(noted, dict) else {"pid": noted}    # as an older Hermes has it
        pid, start = noted.get("pid"), noted.get("start_time")
        if (noted.get("gateway_state") not in ended and isinstance(pid, int) and pid > 0
                and running.alive(pid) and (start is None or not sys.platform.startswith("linux")
                                            or str(start) == supervisor.process_start(pid))):
            return noted
    return {}


def _gone(home: Path) -> str:
    return (f"The Hermes agent at {home} is off JobOS's list of agents: there is no such "
            "directory any more.")


def _ended(dirs: paths.Dirs, home: Path, done: list[str], left: list[str]) -> Removed:
    """What `remove` returns. The agent is taken off the list where nothing is left to do."""
    if not left:
        try:
            _take_off(dirs, home)
        except OSError as error:
            left = [f"The Hermes agent at {home} is still on JobOS's list of agents: {error}"]
    return Removed(done or ([] if left else [
        f"There was nothing of JobOS in the Hermes agent at {home}."]), left)


def _name(agent: dict) -> str:
    """The name under which `hermes` speaks for this agent, whichever it uses when none is
    named: `hermes profile use` changes that one. An agent with a name has its home in a
    directory `profiles`, and Hermes calls the one without `default`."""
    home = Path(agent["home"])
    return agent["profile"] or (home.name if home.parent.name == "profiles" else "default")


def _file_of_another(dirs: paths.Dirs, told: object) -> str | None:
    """The file of another JobOS that the plugin's settings `told` name, if they name one."""
    told = told if isinstance(told, dict) else {}
    return next((told[key] for key, own in own_files(dirs).items()
                 if told.get(key) and not _is_own(told[key], own)), None)


def _is_own(told: object, own: str) -> bool:
    """Whether a value of the plugin's settings names `own`, a file of this JobOS that need not be
    there. The home of one JobOS can be named in two ways, with a link on one of them. A path that
    is not whole is meant from the directory in which the agent runs, and tells nothing here."""
    return (isinstance(told, str) and os.path.isabs(told)
            and paths.is_one_place(Path(told), Path(own)))


def _remove_files(target: Path) -> tuple[bool, list[Path]]:
    """Remove the plugin's files from an agent's copy of it, as `plugin_files` tells them, what
    Python keeps beside them, and each directory that is empty then. Returns whether there were
    any, and what stays because JobOS did not put it there.

    Where the copy is a link, a person made it, and what it leads to is not JobOS's to remove.
    """
    if target.is_symlink():
        return False, [target]
    if not target.is_dir():
        return False, []
    own = plugin_files(target)
    for path in own.values():
        files.remove(path)
    if (target / "__pycache__").is_dir():
        shutil.rmtree(target / "__pycache__")
    for top, _, _ in os.walk(target, topdown=False):
        if not os.listdir(top):
            files.patiently(os.rmdir, top)
    return bool(own), sorted(path for path in target.rglob("*")
                             if path.is_symlink() or not path.is_dir())


def _no_home(home: Path, profile: str | None) -> str:
    who = f"the agent {profile}" if profile else "an agent"
    return (f"Hermes names {home} as the home of {who}, and there is no such directory. `hermes "
            "profile list` shows the agents there are")


def _job_before(dirs: paths.Dirs, agent: dict, had: dict) -> str | None:
    """The job for which this agent works until now, None where that is the one of `agent` already
    or there is none.

    The settings that the plugin `had` count for more than JobOS's list, because Hermes's own
    command changes the job there too. The list still knows the job from before where an install
    ended in the middle, with the new one in the settings."""
    listed = [one["job"] for one in known_agents(dirs) if _same(one["home"], agent["home"])]
    return next((job for job in (hermes_plugin.usage.job(had.get("job")), *listed)
                 if job and job != agent["job"]), None)


def _loses_it(dirs: paths.Dirs, agent: dict, before: str | None, jobs: list[dict]) -> dict | None:
    """The one of `jobs` that is the job `before` of this agent, where no agent has it once this one
    works for the job of `agent`. None otherwise."""
    from jobos import connect       # which imports the server's modules

    kept = {one["job"] for one in _others(dirs, agent["home"]) if Path(one["home"]).is_dir()}
    kept |= {entry.job for entry in connect.entries(dirs)}
    return next((job for job in jobs if job["slug"] == before and before not in kept), None)


def _named(job: dict) -> str:
    return job["name"] or job["slug"]


def _changes(terminal, home: Path, lost: dict, job: dict) -> bool:
    """Ask whether the agent goes over from the job `lost` to `job`, with "No" as what Enter takes.
    After a No, name the commands that give the new job an agent of its own."""
    old, new = _named(lost), _named(job)
    try:
        if terminal.choose(
                f"The Hermes agent at {home} works for {old}, and an agent works for one job. If "
                f"it changes to {new}, no agent has {old} any more: nobody answers questions about "
                "it then, and nobody writes its records. After a No two lines say how "
                f"{new} gets an agent of its own.\nShall this agent change to {new}?",
                ["Yes.", "No."], 1) == 0:
            return True
    except EOFError:
        terminal.say()      # the line in which nothing was typed
    terminal.say(f"Nothing was changed. {_gets_its_own(job)}")
    return False


def _gets_its_own(job: dict) -> str:
    """How a job gets an agent of its own: a sentence, and under it a line for each command."""
    return "\n  ".join([f"This gives {_named(job)} an agent of its own:", *its_own(job["slug"])])


def _status(args: argparse.Namespace) -> int:
    from jobos import hermes_status     # which imports this module

    return hermes_status.main(args)


def _remove(args: argparse.Namespace) -> int:
    dirs, profile = paths.dirs(), args.profile or None
    known = known_agents(dirs)
    named = [agent for agent in known if agent["profile"] == profile]
    agent = named[0] if len(named) == 1 else None
    if agent is None:
        # The list has none of this name, or more than one agent without a name: each was the
        # one that `hermes` used on its day. Hermes says which one is meant.
        command = program()
        if command is None:
            who = f"the agent {profile}" if profile else "the default agent"
            print("jobos: the `hermes` command was not found, and JobOS's list of agents does not "
                  f"say where {who} is. Put `hermes` on the PATH, then run this again.",
                  file=sys.stderr)
            return 1
        try:
            home = Hermes(command, profile).home()
        except HermesFailed as error:
            print(f"jobos: {error}", file=sys.stderr)
            return 1
        agent = next((each for each in known if _same(each["home"], home)), None)
    if agent is None:
        if not shut({"home": home}) and not home.is_dir():
            print(f"jobos: {_no_home(home, profile)}.", file=sys.stderr)
            return 1
        print(f"The Hermes agent at {home} was not on JobOS's list of agents. One that was "
              "installed before there was a list is not on it.")
        agent = {"home": str(home), "profile": profile, "job": ""}
    removed = remove(dirs, agent)
    for sentence in removed.done:
        print(sentence)
    for sentence in removed.left:
        print(f"jobos: {sentence}", file=sys.stderr)
    if removed.left:
        again = f"jobos hermes remove{f' --profile {profile}' if profile else ''}"
        print(f"jobos: Run `{again}` again when that is put right. It goes on from there.",
              file=sys.stderr)
        return 1
    return 0


def _in_words(names: list[str]) -> str:
    return " and ".join([", ".join(names[:-1]), names[-1]] if names[1:] else names)


def _why_it_stays_on(hermes: Hermes) -> str:
    """Why the plugin, which is on, is not switched off and on again, as the end of a sentence.
    Empty where it can be: no platform then gets tools that a person took from it."""
    lacking = hermes.platforms_without(PLUGIN)
    if lacking is None:
        return ("Hermes did not say for certain whether that would give JobOS's tools back to a "
                "platform from which they were taken")
    if lacking:
        return (f"Hermes would then give JobOS's tools back to the platform"
                f"{'s' if lacking[1:] else ''} {_in_words(lacking)}, from which they were taken")
    return ""


def _option(args: argparse.Namespace, name: str) -> str | None:
    """What an option was given, with `off` in small letters however it was written, or None
    where it was not given."""
    given = getattr(args, name, None)
    return "off" if given is not None and given.lower() == "off" else given


def _install(args: argparse.Namespace) -> int:
    from jobos import accounts, hermes_records, hermes_replies      # which import this module

    # The daily pass and its delivery are written on request. `jobos setup` installs with a
    # job and an agent alone, and so does a person who leaves the pass as it is.
    evening, deliver = _option(args, "evening"), _option(args, "deliver")
    screens, records = _option(args, "evening_screens"), _option(args, "records")
    replies, replies_to = _option(args, "replies"), None
    if evening not in (None, "off") and hermes_plugin.evening.schedule(evening) is None:
        print("jobos: --evening takes a time of day written HH:MM, such as 18:30, or the "
              f"word off. It was given {evening!r}.", file=sys.stderr)
        return 2
    if screens is not None and screens.lower() not in ("on", "off"):
        print(f"jobos: --evening-screens takes the word on or off, and not {screens!r}.",
              file=sys.stderr)
        return 2
    if records is not None and records.lower() not in ("on", "off"):
        print(f"jobos: --records takes the word on or off, and not {records!r}.", file=sys.stderr)
        return 2
    if replies is not None:
        replies, replies_to, why = hermes_replies.given(replies)
        if why:
            print(f"jobos: {why}", file=sys.stderr)
            return 2
    if deliver is not None and deliver.split() != [deliver]:
        print("jobos: --deliver takes one word without spaces, as `hermes cron create "
              "--deliver` takes it, such as telegram, telegram:123456 or telegram,discord, or "
              f"the word off. It was given {deliver!r}.", file=sys.stderr)
        return 2
    if deliver is not None and deliver.lower() in NOT_OFF:
        print(f"jobos: --deliver takes the word off for sending no message, and not {deliver!r}.",
              file=sys.stderr)
        return 2
    if deliver is not None and "origin" in deliver.lower().split(","):
        print(f"jobos: --deliver does not take `origin`. {hermes_records.ORIGIN}", file=sys.stderr)
        return 2
    dirs = paths.prepare(paths.dirs())
    try:
        store = Store(run.store_path(dirs))     # records that cannot be opened are refused
        try:
            jobs = store.jobs()
            job = store.job(which_job.meant(args.job, jobs))
            looks = store.job_settings.all(job["slug"])["looks"]
            is_read = bool(store.tasks.reader(job["slug"]))
            bot = store.outbox.reaches(job["slug"], "replies", "admin")
        finally:
            store.close()
    except StoreError as error:
        print(f"jobos: {error}", file=sys.stderr)
        return 1
    try:
        # Worked out before the agent is touched: where the server's settings name no
        # address that can be listened on, nothing has been copied or enabled.
        values = settings(dirs, job["slug"])
    except ValueError as error:
        print(f"jobos: {error}", file=sys.stderr)
        return 1
    except OSError as error:
        # The file of the owner token, where it cannot be read or made. It is said as
        # `cli.main` says a file that the system refuses: by its path as it is written.
        print(f"jobos: {paths.refused(error) or error}", file=sys.stderr)
        return 1
    if screens is not None:
        # Before the time: where Hermes does not take this, no pass is on that reads the screens.
        values["evening_screens"] = hermes_plugin.evening.WITHOUT if screens == "off" else ""
    if evening is not None:
        # "Off" is the empty text: Hermes's command would keep the word as no text.
        values["evening"] = "" if evening == "off" else evening
    if deliver is not None and deliver.lower() in ("off", SENDS_NONE):
        deliver = SENDS_NONE

    command = program()
    if command is None:
        print("jobos: the `hermes` command was not found. Install Hermes Agent first "
              "(https://github.com/NousResearch/hermes-agent), then run this again.",
              file=sys.stderr)
        return 1
    hermes = Hermes(command, args.profile)
    stays = ""      # why a plugin that is on is not switched off and on again
    left = ""       # what there is to say of the agent, besides the error, if the next step fails
    try:
        home = hermes.home()
        if not home.is_dir():
            makes = (f", and `{by_hand(None, f'profile create {args.profile}')}` makes this one"
                     if args.profile else "")
            print(f"jobos: {_no_home(home, args.profile)}{makes}.", file=sys.stderr)
            return 1
        agent = {"home": str(home), "profile": args.profile or None, "job": job["slug"]}
        # Before anything is changed, so that whoever ends the command at its question, or named a
        # place that Hermes does not know, has the agent as it was.
        meetings = hermes_records.Meetings(
            hermes, f"jobos hermes install {job['slug']}"
                    + (f" --profile {args.profile}" if args.profile else ""),
            args.profile, records and records.lower(), deliver,
            is_for_them=replies is None, evening=evening,
            runs=runs_in_background(agent))
        drafts = hermes_replies.Replies(meetings, job["slug"], replies, replies_to, looks, is_read,
                                        bot)
        terminal = hermes_records.somebody_there()
        before = _job_before(dirs, agent, meetings.had)
        lost = _loses_it(dirs, agent, before, jobs)
        if lost and terminal and not _changes(terminal, home, lost, job):
            return 1
        if why := meetings.settle(terminal) or drafts.settle(terminal):
            print(f"jobos: {why}", file=sys.stderr)
            return 2
        if meetings.was_asked or drafts.was_asked:
            print(TAKES_LONG, flush=True)
        if not meetings.was_asked or evening not in (None, "off"):
            deliver = meetings.deliver      # of which the answer to the question says it itself
        values |= meetings.values() | drafts.values()
        target = copy_plugin(home)
        for key, value in values.items():
            # Only the job can be a text that Hermes would store as something else: the
            # other values are paths, an address, a time of day, the plugin's word for a pass
            # without the screens and two deliveries, and none of the deliveries that Hermes knows
            # is such a text. Of `on` and `off` for the records and for the replies Hermes makes
            # the two values of a switch, and the plugin takes them so.
            hermes.ask("config", "set", f"{ENTRY}.settings.{key}",
                       as_text(value) if key == "job" else value)
        # Hermes does nothing where it is to switch on a plugin that is on, and a gateway that
        # is running would go on without what was just written.
        was_on = hermes.has_on(PLUGIN)
        if was_on:
            stays = _why_it_stays_on(hermes)
        if was_on and not stays:
            left = ("What was set is written, and a gateway that is running has it after "
                    f"{gateway_restart(agent)}.")
            hermes.ask("plugins", "disable", PLUGIN)
            left = (f"The JobOS plugin is switched off now in the Hermes agent at {home}, and "
                    f"`{by_hand(args.profile, f'plugins enable {PLUGIN}')}` switches it on.")
        if not stays:
            hermes.ask("plugins", "enable", PLUGIN)
        left = ""
        # Last, so that an agent on the list is one that was set up to the end.
        files.write_json(agents_file(dirs), _others(dirs, home) + [agent])
    except (HermesFailed, OSError) as error:
        print(f"jobos: {error}", file=sys.stderr)
        if left:
            print(f"jobos: {left}", file=sys.stderr)
        return 1
    # The tools are named from what the plugin tells the model of them, so that this
    # sentence names every tool the plugin has, whatever is added to it.
    tools = [schema["name"] for schema in vars(hermes_plugin.schemas).values()
             if isinstance(schema, dict) and "name" in schema]
    print(f"The Hermes agent at {home} has the JobOS tools for {job['name'] or job['slug']}: "
          f"{_in_words(tools)}.")
    # The gateway goes by what was set once it has loaded the plugin. It does so when the plugin
    # is switched on, if it runs then, and at its own start. Hermes does not end with an error
    # where a gateway that is running did not do it, so the restart is named as well.
    since = "from the gateway's next start on"
    if stays:
        print(f"The plugin is in {target}. It was switched on already and was not switched off "
              f"and on again, because {stays}. A gateway that is running goes on by what it had, "
              f"and has what was set now after {gateway_restart(agent)}.")
    else:
        since = f"from now on where a gateway runs, and otherwise {since}"
        print(f"The plugin is in {target}. It was switched {'off and on again' if was_on else 'on'}"
              ", so a gateway that is running has loaded it with what was set, and a session that "
              "is started from now on has the tools. A gateway that still answers without them "
              f"has them after {gateway_restart(agent)}.")
    if evening == "off":
        print(f"The daily pass is off {since}.")
    elif evening is not None:
        status = by_hand(args.profile, "cron status")
        print(f"Every day at {evening} the agent makes the records of the job's meetings and "
              f"of the day. Hermes has the cron job `{hermes_plugin.evening.NAME}` for that "
              f"{since}. Scheduled jobs run only while Hermes's gateway runs: `{status}` says "
              "whether it does.")
    is_on = evening not in (None, "off")
    if screens is not None:
        # The sentence about a target for the message says as well what a pass needs.
        needs = "" if is_on or deliver not in (None, SENDS_NONE) else (
            " A pass runs only where a time is set for it with `--evening HH:MM`.")
        print((f"The daily pass reads the screens again {since}." if screens != "off" else
               f"The daily pass works without the screens {since}: it writes the day from the "
               "times of the recordings and the meetings.") + needs)
    kept = ("The records are kept as notes on the JobOS server, and the answer of a run is "
            "written to a file in the agent's home.")
    if deliver == SENDS_NONE:
        print(f"No message is sent when a daily pass is done, {since}. {kept}")
    elif deliver is not None:
        print(f"The day's record is sent to `{deliver}` when a daily pass is done, {since}. A day "
              "that holds nothing to record brings no message."
              + ("" if is_on else " A pass runs only where a time is set for it with "
                                  "`--evening HH:MM`."))
    elif is_on:
        # Of a delivery that was set before, or with Hermes's own command, nothing is asked
        # here. So it is said what becomes of one.
        print(f"{kept} `--deliver TARGET` has the day's record sent to you as a message, to "
              "`telegram` for example. A delivery that was set before is kept.")
    # Last of all that is done, so that the gateway that starts has the plugin with what was set.
    meetings.start(command, home)
    goes_on = [] if before is None else meetings.goes_on(
        next((_named(one) for one in jobs if one["slug"] == before), before), _named(job),
        drafts.replies is None and drafts.are_on())
    # Of a place that both go to, that nobody could check it is said once.
    for line in dict.fromkeys(goes_on + meetings.said(since, home, drafts.are_on())
                              + drafts.said(since, home)):
        print(line)
    if not meetings.unsigned:       # which the question has said, with the same command
        accounts.hint(hermes, args.profile)
    if lost and not terminal:       # at a terminal the person has agreed to it
        print(f"This agent worked for {_named(lost)} until now, and no agent has that job any "
              f"more. {_gets_its_own(lost)}")
    return 0
