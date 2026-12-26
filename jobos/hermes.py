"""`jobos hermes ...`: connect a Hermes agent to a job.

Hermes loads a plugin from the `plugins` directory of an agent's home. The JobOS plugin is a
directory of this package, `jobos/hermes_plugin`, written to stand alone there. Installing it
is copying that directory, its code and manifest and the skill it ships, enabling the plugin,
and giving it the settings it reads: the job, the file the running server writes about
itself, the server's address on this computer, and the file that holds the owner token.

Hermes's own command is asked where the agent's home is, and it writes the settings, so both
are right for every way Hermes can be installed. This command therefore needs `hermes` on the
`PATH`, and it runs on the computer that runs the JobOS server, as the account that owns it.

`--evening` sets one more setting, the time of the daily pass in which the agent makes the
records of the job's meetings and of the day. The plugin makes the cron job for it when
Hermes next loads the plugin: a job gets its toolsets where it is made, and Hermes's command
line has no way to give a job the plugin's tools alone.
"""

from __future__ import annotations

import argparse
import shutil
import subprocess
import sys
from pathlib import Path

from jobos import files, hermes_plugin, paths
from jobos.server import run, running
from jobos.server.store import Store, StoreError

PLUGIN = "jobos"
"""The plugin's name in Hermes, as its manifest gives it."""

NOT_KEPT = frozenset({"true", "false", "yes", "no", "on", "off", "null", "none", "nil", "nan",
                      "inf", "infinity"})
"""Short names that `hermes config set` might store as something other than text. Hermes
Agent 1.1.0 was seen to store `off` and `no` as false, `on` as true and `none` as nothing.
The other words are of the same kind and are here to be safe: a name that is written in
quotes is read rightly whether or not Hermes would have changed it."""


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
    install.set_defaults(run=_install)


class HermesFailed(Exception):
    def __init__(self, words: tuple[str, ...], said: str):
        super().__init__(f"`hermes {' '.join(words)}` failed: {said or 'it said nothing'}")


def program() -> list[str] | None:
    """The `hermes` command of this computer, or None when there is none on the `PATH`."""
    found = shutil.which("hermes")
    return [found] if found else None


class Hermes:
    """The `hermes` command, speaking for one agent."""

    def __init__(self, command: list[str], profile: str | None = None):
        self.command = command + (["-p", profile] if profile else [])

    def ask(self, *words: str) -> str:
        """What the command prints. Raises `HermesFailed` when it ends with an error."""
        try:
            done = subprocess.run(self.command + list(words), capture_output=True, text=True,
                                  stdin=subprocess.DEVNULL, timeout=180)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise HermesFailed(words, str(error)) from None
        if done.returncode != 0:
            said = (done.stderr.strip() or done.stdout.strip()).splitlines()
            raise HermesFailed(words, said[-1] if said else "")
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
            "token_file": str(dirs.config / "owner-token"),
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


def _install(args: argparse.Namespace) -> int:
    # The daily pass is the one setting that is written on request. `jobos setup` installs
    # with a job and an agent alone, and so does a person who leaves the pass as it is.
    evening = getattr(args, "evening", None)
    if evening not in (None, "off") and hermes_plugin.evening.schedule(evening) is None:
        print("jobos: --evening takes a time of day written HH:MM, such as 18:30, or the "
              f"word off. It was given {evening!r}.", file=sys.stderr)
        return 2
    dirs = paths.prepare(paths.dirs())
    try:
        store = Store(run.store_path(dirs))     # records that cannot be opened are refused
        try:
            job = store.job(args.job)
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
    if evening is not None:
        # "Off" is the empty text: Hermes's command would keep the word as no text.
        values["evening"] = "" if evening == "off" else evening

    command = program()
    if command is None:
        print("jobos: the `hermes` command was not found. Install Hermes Agent first "
              "(https://github.com/NousResearch/hermes-agent), then run this again.",
              file=sys.stderr)
        return 1
    hermes = Hermes(command, args.profile)
    try:
        home = hermes.home()
        if not home.is_dir():
            who = f"the agent {args.profile}" if args.profile else "an agent"
            print(f"jobos: Hermes names {home} as the home of {who}, and there is no such "
                  "directory. `hermes profile list` shows the agents there are.",
                  file=sys.stderr)
            return 1
        target = copy_plugin(home)
        hermes.ask("plugins", "enable", PLUGIN)
        for key, value in values.items():
            # Only the job can be a text that Hermes would store as something else: the
            # other values are paths, an address and a time of day.
            hermes.ask("config", "set", f"plugins.entries.{PLUGIN}.settings.{key}",
                       as_text(value) if key == "job" else value)
    except (HermesFailed, OSError) as error:
        print(f"jobos: {error}", file=sys.stderr)
        return 1
    # The tools are named from what the plugin tells the model of them, so that this
    # sentence names every tool the plugin has, whatever is added to it.
    tools = [schema["name"] for schema in vars(hermes_plugin.schemas).values()
             if isinstance(schema, dict) and "name" in schema]
    print(f"The Hermes agent at {home} has the JobOS tools for {job['name'] or job['slug']}: "
          f"{', '.join(tools[:-1])} and {tools[-1]}.")
    print(f"The plugin is in {target}. A session that is started from now on has the tools; "
          "a gateway that is running has them after `hermes gateway restart`.")
    if evening == "off":
        print("The daily pass is off, from Hermes's next start.")
    elif evening is not None:
        status = f"hermes {f'-p {args.profile} ' if args.profile else ''}cron status"
        print(f"Every day at {evening} the agent makes the records of the job's meetings and "
              f"of the day. Hermes makes the cron job `{hermes_plugin.evening.NAME}` for that "
              "when it next starts a chat or its gateway. Scheduled jobs run only while "
              f"Hermes's gateway runs: `{status}` says whether it does.")
    return 0
