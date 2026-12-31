"""`jobos connect` and `jobos disconnect`: enter a job into an AI agent of this computer, and take
it out again.

`jobos mcp JOB` is a program that gives an agent the tools for one job (`jobos.mcp`). An agent
starts it once its settings have an entry for it, and each agent keeps its settings in a place and a
form of its own. This module knows six agents (`AGENTS`): where each keeps its settings, in which
form, and what the person does so that a change counts. That is what the makers' own pages said on
December 29, 2026.

Claude Code, Codex and Gemini CLI have a command for their settings, and that command makes the
change: the form of the file is the agent's own business, and one that is open can be writing it.
JobOS reads the file before and after, because the file tells whether the entry is there and the
command only tells how it ended. The three others have a JSON file that their makers have a person
edit, and JobOS changes the text of the one entry in it (`jobos.jsontext`).

The entry is called `jobos-JOB`. What stands there under that name is one of four things (`Stand`).
An entry that JobOS did not make, or that was changed since, is the person's: it is named and left
alone. A file that cannot be read as what it should be is left alone as well, and the person gets
the entry to put in, with the place where it belongs.

JobOS notes what it has entered in `agent-entries.json` in its state directory. `jobos disconnect`
and whatever else has to know of the entries goes by that list and searches no settings.
"""

from __future__ import annotations

import argparse
import enum
import errno
import json
import os
import re
import stat
import subprocess
import sys
import time
import tomllib
from collections.abc import Callable
from pathlib import Path
from typing import Any, NamedTuple

from jobos import files, jsontext, mcp, paths, programs
from jobos.jsontext import Unexpected
from jobos.server import which_job
from jobos.server.store import StoreError

SECONDS = 120
"""How long an agent's own command may take. Those of today are done within some seconds."""

_FOR_JOIN = re.compile(r".*[.:/].*|[A-Za-z0-9]{4}(?:[- ]?[A-Za-z0-9]{4}){2}")
"""A word with which a person pairs a computer: an address, or a pairing code, which is three
groups of four."""


class NotDone(Exception):
    """An agent's settings are not changed. The text says why, as a sentence for the person."""


class Entry(NamedTuple):
    """A job in the settings of an agent."""

    agent: str
    """The word by which a command names the agent."""
    job: str
    file: str
    made: dict
    """What the settings hold under its name, as JobOS or the agent's own command wrote it."""

    @property
    def name(self) -> str:
        """The name of the entry in the settings."""
        return f"jobos-{self.job}"


class Stand(enum.Enum):
    """What an agent's settings have under the name of an entry."""

    NONE = "none"
    CURRENT = "current"
    """The entry, as this JobOS writes it."""
    OLDER = "older"
    """The entry as JobOS made it, which this JobOS writes otherwise."""
    OTHER = "other"
    """An entry that JobOS did not make, or that was changed since."""


# -- the agents ------------------------------------------------------------------------------

class Agent:
    """An agent that keeps its settings in a JSON file, which JobOS changes."""

    word: str
    """How a command names it."""
    name: str
    """How a sentence names it."""
    anew: str
    """What the person does so that a change counts, as a sentence."""
    outer = "mcpServers"
    """What the file calls the entries."""
    more: dict = {}
    """What an entry holds beside the program and its arguments."""
    said_anyway = {"type": ("stdio",), "env": ({},), "enabled": (True,)}
    """What an entry can also say in so many words, and what then says no more than its absence. A
    program that writes the settings can add it."""

    def file(self) -> Path | None:
        """Where the settings are. None where JobOS cannot tell."""
        raise NotImplementedError

    def place(self) -> str:
        """The same for the person, as the end of a sentence."""
        return str(self.file())

    def is_here(self) -> bool:
        """Whether the agent is on this computer."""
        return self.file().parent.is_dir()

    def unable(self) -> str:
        """Why JobOS cannot change the settings, as a sentence. Empty where it can try."""
        return ""

    def hindrance(self) -> str:
        """Why JobOS does not enter a job here, in the same way."""
        return (self.unable() if self.is_here() else
                f"{_capital(self.name)} was not found on this computer.")

    def read(self, file: Path) -> dict:
        """The entries in the settings, each by its name. Raises `Unexpected` for a file that is
        not what it should be, and `OSError`."""
        return jsontext.members(_text(file).removeprefix("\ufeff"), self.outer)

    def made_of(self, words: list[str]) -> dict:
        """The entry that has the agent start `words`."""
        return {**self.more, "command": words[0], "args": words[1:]}

    def is_same(self, found: object, made: dict) -> bool:
        """Whether the entry `found` says what `made` says. Everything that it says beside that was
        the person's to say, and makes it another one."""
        return isinstance(found, dict) and self._bare(found) == self._bare(made)

    def _bare(self, entry: dict) -> dict:
        return {key: value for key, value in entry.items()
                if value not in self.said_anyway.get(key, ())}

    def put(self, file: Path, name: str, made: dict, there: bool) -> str:
        """Put the entry into the settings, in the place of the one that is `there`. Returns how
        that ended, as the beginning of a sentence. Raises `NotDone`, `Unexpected` or `OSError`."""
        _change(file, lambda text: jsontext.put(text, self.outer, name, made))
        return "The file was written"

    def take(self, file: Path, name: str) -> str:
        """Take the entry out of the settings, with the same results."""
        _change(file, lambda text: jsontext.drop(text, self.outer, name))
        return "The file was written"

    def shown(self, entry: Entry) -> str:
        """The entry as a person puts it into the settings."""
        return json.dumps({self.outer: {entry.name: entry.made}}, indent=2, ensure_ascii=False)

    def by_hand(self, name: str, file: str) -> str:
        """How a person takes an entry out, as the end of a sentence."""
        return f"take `{name}` under `{self.outer}` out of {file}"


class _ByCommand(Agent):
    """An agent whose own command changes its settings."""

    command: str
    adds: tuple[str, ...]
    takes: tuple[str, ...]
    """What the command is given to add an entry, up to its name, and to take one out."""

    def is_here(self) -> bool:
        return program(self.command) is not None or self.file().is_file()

    def unable(self) -> str:
        return "" if program(self.command) else (
            f"The command `{self.command}`, with which {self.name} changes its settings, was not "
            "found.")

    def added(self, name: str, made: dict) -> list[str]:
        """The words of the command that adds an entry. Those behind `--` are the entry's: they
        begin with a hyphen themselves, and the command would take them for its own."""
        return [*self.adds, name, "--", made["command"], *made["args"]]

    def for_file(self, file: Path) -> dict[str, str | None]:
        """The variables with which the command works on this file, whatever the shell has now that
        starts it. None is for one that must not be set."""
        raise NotImplementedError

    def put(self, file: Path, name: str, made: dict, there: bool) -> str:
        return self._run(file, *self.added(name, made))

    def take(self, file: Path, name: str) -> str:
        return self._run(file, *self.takes, name)

    def by_hand(self, name: str, file: str) -> str:
        if program(self.command) is None:
            return super().by_hand(name, file)
        return f"run `{' '.join((self.command, *self.takes, name))}`"

    def _run(self, file: Path, *words: str) -> str:
        start = program(self.command)
        if start is None:
            raise NotDone(self.unable())
        changed = {**os.environ, **self.for_file(file)}
        said = f"`{' '.join((self.command, *words[:2]))}`"
        try:
            # In the home of the account: an agent also reads the settings of the project in whose
            # directory it is started.
            done = subprocess.run(
                [*start, *words], cwd=Path.home(), stdin=subprocess.DEVNULL, capture_output=True,
                text=True, encoding="utf-8", errors="replace", timeout=SECONDS,
                env={name: value for name, value in changed.items() if value is not None},
                **programs.quiet(), **programs.of_the_person())
        except subprocess.TimeoutExpired:
            return f"{said} did not end within {SECONDS} seconds"
        except OSError as error:
            raise NotDone(f"{said} could not be started: {error.strerror or error}.") from None
        if done.returncode == 0:
            return f"{said} ended well"
        lines = (done.stderr.strip() or done.stdout.strip()).splitlines()
        return f"{said} failed: {lines[-1].strip().rstrip('.') if lines else 'it said nothing'}"


class _ClaudeCode(_ByCommand):
    word, name, command = "claude-code", "Claude Code", "claude"
    anew = "Start a new session of Claude Code. `/mcp` in it shows whether JobOS is connected."
    adds = ("mcp", "add", "--scope", "user", "--transport", "stdio")
    takes = ("mcp", "remove", "--scope", "user")

    def file(self) -> Path:
        return (_named("CLAUDE_CONFIG_DIR") or Path.home()) / ".claude.json"

    def for_file(self, file: Path) -> dict[str, str | None]:
        # The rest of its settings lies in `~/.claude`, so the variable cannot name the home.
        own = file != Path.home() / ".claude.json"
        return {"CLAUDE_CONFIG_DIR": str(file.parent) if own else None}

    def put(self, file: Path, name: str, made: dict, there: bool) -> str:
        if there:       # It refuses to add an entry whose name is taken.
            said = self.take(file, name)
            if name in self.read(file):
                return said
        return super().put(file, name, made, there)


class _ClaudeApp(Agent):
    word, name = "claude-app", "the Claude application"
    anew = "Quit the Claude application completely, and start it again."

    def file(self) -> Path | None:
        if _system() == "win32":
            return None
        return self._directories()[0] / "claude_desktop_config.json"

    def place(self) -> str:
        if self.file() is not None:
            return super().place()
        roaming, *_, package = self._directories()
        return ("the file that the application opens under Settings, Developer, Edit Config ("
                + _in_a_row([str(directory / "claude_desktop_config.json") for directory in (
                    roaming, package / "LocalCache" / "Roaming" / "Claude")], "or") + ")")

    def is_here(self) -> bool:
        return any(directory.is_dir() for directory in self._directories())

    def unable(self) -> str:
        return "" if self.file() else (
            "The pages of its maker name more than one place for the settings of the Claude "
            "application on Windows, and JobOS cannot tell which of them counts.")

    @staticmethod
    def _directories() -> list[Path]:
        if _system() == "darwin":
            return [Path.home() / "Library" / "Application Support" / "Claude"]
        if _system() != "win32":
            return [_config_home() / "Claude"]
        roaming, local = (Path(os.environ.get(name) or Path.home() / "AppData" / default)
                          for name, default in (("APPDATA", "Roaming"), ("LOCALAPPDATA", "Local")))
        return [roaming / "Claude", local / "Claude-Data",
                local / "Packages" / "Claude_pzs8sxrjxfjjc"]


class _Codex(_ByCommand):
    word, name, command = "codex", "Codex", "codex"
    anew = ("Start a new session of Codex, where `/mcp` shows the entry. The ChatGPT application "
            "and the extension for an editor read the same settings, and have to be restarted.")
    outer = "mcp_servers"
    adds, takes = ("mcp", "add"), ("mcp", "remove")

    def file(self) -> Path:
        return (_named("CODEX_HOME") or Path.home() / ".codex") / "config.toml"

    def for_file(self, file: Path) -> dict[str, str | None]:
        # Codex makes its usual directory where there is none, and refuses to start where the
        # variable names one that is not there.
        own = file != Path.home() / ".codex" / "config.toml"
        return {"CODEX_HOME": str(file.parent) if own else None}

    def read(self, file: Path) -> dict:
        try:
            found = tomllib.loads(_text(file)).get(self.outer, {})
        except tomllib.TOMLDecodeError as error:
            raise Unexpected(f"it is not TOML ({error})") from None
        if not isinstance(found, dict):
            raise Unexpected(f"`{self.outer}` in it is not a table")
        return found

    def _bare(self, entry: dict) -> dict:
        # Codex notes in the entry itself for which of the tools the person has said that it need
        # not ask again.
        return {key: value for key, value in super()._bare(entry).items() if key != "tools"}

    def shown(self, entry: Entry) -> str:
        # A text and a list of texts are written in JSON as TOML has them.
        return "\n".join((f"[{self.outer}.{entry.name}]", *(
            f"{key} = {json.dumps(value, ensure_ascii=False)}"
            for key, value in entry.made.items())))


class _Cursor(Agent):
    word, name = "cursor", "Cursor (Grok Build)"
    anew = "Restart Cursor (Grok Build)."
    more = {"type": "stdio"}

    def file(self) -> Path:
        return Path.home() / ".cursor" / "mcp.json"


class _VSCode(Agent):
    word, name = "vscode", "VS Code"
    anew = ("Start a new session of Copilot in VS Code. GitHub Copilot CLI has the tools as well, "
            "because it reads the same file.")
    more = {"type": "stdio", "tools": ["*"]}
    said_anyway = Agent.said_anyway | {"type": ("stdio", "local")}

    def file(self) -> Path:
        return (_named("COPILOT_HOME") or Path.home() / ".copilot") / "mcp-config.json"

    def is_here(self) -> bool:
        home = {"darwin": Path.home() / "Library" / "Application Support",
                "win32": Path(os.environ.get("APPDATA") or Path.home() / "AppData" / "Roaming")}
        own = home.get(_system(), _config_home()) / "Code"
        return program("code") is not None or own.is_dir()


class _Gemini(_ByCommand):
    word, name, command = "gemini", "Gemini CLI", "gemini"
    anew = ("Start Gemini CLI anew, in a folder that you have told it to trust. In another one it "
            "starts no program. `/mcp` lists the tools.")
    adds = ("mcp", "add", "--scope", "user", "--transport", "stdio")
    takes = ("mcp", "remove", "--scope", "user")

    _COMMENT = re.compile(r'("(?:[^"\\\n]|\\.)*")|//[^\n]*|/\*.*?\*/', re.DOTALL)
    """A comment, which this file can have, or a text, in which the same signs are none."""

    def file(self) -> Path:
        return (_named("GEMINI_CLI_HOME") or Path.home()) / ".gemini" / "settings.json"

    def for_file(self, file: Path) -> dict[str, str | None]:
        return {"GEMINI_CLI_HOME": str(file.parent.parent)}

    def added(self, name: str, made: dict) -> list[str]:
        return [*self.adds, name, made["command"], "--", *made["args"]]

    def read(self, file: Path) -> dict:
        return jsontext.members(self._COMMENT.sub(lambda found: found[1] or " ", _text(file)),
                                self.outer)


AGENTS: dict[str, Agent] = {agent.word: agent for agent in (
    _ClaudeCode(), _ClaudeApp(), _Codex(), _Cursor(), _VSCode(), _Gemini())}
"""The agents that JobOS knows, each by the word that names it in a command."""


def able() -> list[Agent]:
    """The agents of this computer into which JobOS can enter a job."""
    return [agent for agent in AGENTS.values() if not agent.hindrance()]


def _in_a_row(names: list[str], word: str) -> str:
    """Several names in a sentence, with `word` in front of the last one."""
    *before, last = names
    return f"{', '.join(before)} {word} {last}" if before else last


EVERY_ONE = _in_a_row([agent.name for agent in AGENTS.values()], "or")
"""Their names, for a sentence."""


def _system() -> str:
    return sys.platform


def _named(variable: str) -> Path | None:
    """The directory that a variable of an agent names, as a whole path: the agent's command is
    started in another directory than this one. None where it names none."""
    value = os.environ.get(variable)
    return Path(value).absolute() if value else None


def _config_home() -> Path:
    """`XDG_CONFIG_HOME` as the XDG rules read it: a relative path there does not count."""
    value = os.environ.get("XDG_CONFIG_HOME")
    return Path(value) if value and os.path.isabs(value) else Path.home() / ".config"


def program(name: str) -> list[str] | None:
    """An agent's own command, as the start of one. None where there is none: neither on the `PATH`
    nor in the directory into which the installers of Claude Code and Codex put it, which a
    terminal has on its `PATH` only if it was opened afterward."""
    found = programs.find(name) or programs.which(name, str(Path.home() / ".local" / "bin"))
    return [found] if found else None


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


# -- the files of the agents -----------------------------------------------------------------

EMPTY_SECONDS = 1.0
"""How long an empty file may be one that its program is writing: such a program can empty the file
first and fill it afterward."""

TRIES = 5
"""How often a change is made anew because the file was written meanwhile."""


def _bytes(file: Path) -> bytes | None:
    """What the file holds. None where there is none."""
    try:
        return files.patiently(file.read_bytes)
    except FileNotFoundError:
        return None


def _whole(file: Path) -> bytes | None:
    """The same, and for an empty file what stands in it as soon as its program has filled it. One
    that stays empty is an empty one."""
    until = time.monotonic() + EMPTY_SECONDS
    while (found := _bytes(file)) == b"" and time.monotonic() < until:
        time.sleep(0.05)
    return found


def _decoded(found: bytes | None) -> str:
    try:
        return (found or b"").decode("utf-8")
    except UnicodeDecodeError:
        raise Unexpected("it is not text in UTF-8") from None


def _text(file: Path) -> str:
    """The text of the file, and an empty one where there is none."""
    return _decoded(_whole(file))


def _change(file: Path, change: Callable[[str], str]) -> None:
    """Put what `change` makes of the file's text in its place, in one step and with the rights that
    the file has. A new one is for the person alone, because such settings can hold keys. What a
    link leads to is changed, and the link stays.

    The program that the file belongs to can write it at the same moment. What it has written since
    the file was read is not replaced: the change is made anew from there. Raises `NotDone` where
    that does not end."""
    there = Path(os.path.realpath(file))
    for _ in range(TRIES):
        was = _whole(there)
        text = _decoded(was)
        mark = "\ufeff" if text.startswith("\ufeff") else ""
        changed = mark + change(text.removeprefix(mark))
        if changed == text:
            return
        mode = 0o600
        if was is not None:
            if not os.access(there, os.W_OK):       # which would not keep it from being replaced
                raise PermissionError(errno.EACCES, os.strerror(errno.EACCES), str(file))
            mode = stat.S_IMODE(there.stat().st_mode)
        if files.write_atomic(there, changed, mode=mode, still=lambda: _bytes(there) == was):
            return
    raise NotDone(f"Another program goes on writing {file}. Try it again later.")


# -- what JobOS has entered ------------------------------------------------------------------

def entries_file(dirs: paths.Dirs) -> Path:
    """The list of what JobOS has entered."""
    return dirs.state / "agent-entries.json"


def _held(dirs: paths.Dirs) -> list:
    """What stands on the list, as it is there. Raises `NotDone` where the file cannot be read or
    holds no list, because nothing tells then what was entered."""
    path, nothing = entries_file(dirs), object()
    try:
        held = files.read_json(path, default=nothing)
    except OSError as error:
        why = (error.strerror or str(error)).rstrip(".")
    else:
        if isinstance(held, list):
            return held
        if held is nothing and not os.path.lexists(path):
            return []
        why = "it does not hold a list"
    raise NotDone(f"JobOS's list of its entries in AI agents, {path}, cannot be used: {why}.")


def entries(dirs: paths.Dirs) -> list[Entry]:
    """What JobOS has entered into the agents of this computer, the newest at the end. A list that
    is missing or cannot be used is an empty one, and what is no entry in it is left out: `not_all`
    tells of both."""
    try:
        return [Entry(one["agent"], one["job"], one["file"], one["made"])
                for one in _held(dirs) if _is_entry(one)]
    except NotDone:
        return []


def not_all(dirs: paths.Dirs) -> str:
    """Why `entries` does not tell all that JobOS has entered, in sentences with what a person can
    do about it. Empty where it does."""
    try:
        if all(map(_is_entry, _held(dirs))):
            return ""
        why = (f"JobOS's list of its entries in AI agents, {entries_file(dirs)}, has something on "
               "it that this JobOS does not know.")
    except NotDone as error:
        why = str(error)
    return (f"{why} Take the entries whose names begin with `jobos-` out of the settings of your "
            "AI agents yourself, and then delete the list.")


def _is_entry(one: object) -> bool:
    """Whether something on the list is an entry. By its file an agent's settings are changed, so
    that has to be a whole path."""
    return (isinstance(one, dict) and isinstance(one.get("job"), str)
            and isinstance(one.get("agent"), str) and one["agent"] in AGENTS
            and isinstance(one.get("file"), str) and Path(one["file"]).is_absolute()
            and isinstance(one.get("made"), dict))


def _note(dirs: paths.Dirs, entry: Entry) -> None:
    """Put an entry on the list, in the place of the one that it had there."""
    known = entries(dirs)
    if entry not in known:
        _write(dirs, [*(one for one in known if one[:3] != entry[:3]), entry])


def _forget(dirs: paths.Dirs, entry: Entry) -> None:
    known = entries(dirs)
    others = [one for one in known if one[:3] != entry[:3]]
    if len(others) < len(known):
        _write(dirs, others)


def _write(dirs: paths.Dirs, listed: list[Entry]) -> None:
    """Have the list name these entries. What is none stays on it: a newer JobOS can know an agent
    that this one does not. Raises `NotDone` as `_held` does."""
    held = [one for one in _held(dirs) if not _is_entry(one)]
    held += [one._asdict() for one in listed]
    if held:
        files.write_json(entries_file(dirs), held, private=True)
    else:
        files.remove(entries_file(dirs))


def of(agent: Agent, job: str) -> Entry:
    """The entry for a job as this JobOS makes it in the agent's settings of now."""
    return Entry(agent.word, job, agent.place(), agent.made_of(mcp.command(job)))


def stand(dirs: paths.Dirs, entry: Entry) -> Stand:
    """What the agent's settings have now under the name of the entry. Raises `Unexpected` for
    settings that are not what they should be, and `OSError`."""
    return _look(dirs, entry)[0]


def _look(dirs: paths.Dirs, entry: Entry) -> tuple[Stand, Any]:
    """The same, with what the settings have there."""
    agent = AGENTS[entry.agent]
    now = agent.made_of(mcp.command(entry.job))
    found = agent.read(Path(entry.file)).get(entry.name)
    if found is None:
        return Stand.NONE, None
    as_noted = any(agent.is_same(found, one.made) for one in entries(dirs) if one[:3] == entry[:3])
    if agent.is_same(found, now) or as_noted and _starts(found) == _starts(now):
        return Stand.CURRENT, found
    return Stand.OLDER if as_noted else Stand.OTHER, found


def _starts(made: object) -> tuple | None:
    """What an entry has the agent start: the program and its arguments."""
    return (made.get("command"), made.get("args")) if isinstance(made, dict) else None


def another(entry: Entry) -> str | None:
    """The Python of another JobOS that an entry of the list starts, by the rule by which an update
    leaves a role to that one. None where the entry starts this JobOS, or one that is gone. Two
    JobOS with one home have one list."""
    from jobos import update        # which uses this module itself

    return update.of_another(str(entry.made.get("command") or ""), mcp.command(entry.job)[0])


def enter(dirs: paths.Dirs, entry: Entry) -> None:
    """Put the entry into the agent's settings as this JobOS makes it, and onto the list. Raises
    `NotDone`, `Unexpected` or `OSError`, and then an entry that the settings do not have is not on
    the list either."""
    agent, (before, found) = AGENTS[entry.agent], _look(dirs, entry)
    if before is Stand.OTHER:
        raise NotDone(_of_another(entry))
    if before is Stand.CURRENT:
        _note(dirs, entry._replace(made=found))
        return
    now = agent.made_of(mcp.command(entry.job))
    if before is Stand.NONE:
        # First, so that no entry can be there that JobOS does not know.
        _note(dirs, entry._replace(made=now))
    try:
        said = agent.put(Path(entry.file), entry.name, now, before is Stand.OLDER)
    except (NotDone, Unexpected, OSError):
        if before is Stand.NONE:
            _forget(dirs, entry)
        raise
    # Whatever the agent's command said, its settings tell what it did. What it wrote beside the
    # program and the arguments is its own, and is noted with them.
    found = agent.read(Path(entry.file)).get(entry.name)
    if _starts(found) == _starts(now):
        _note(dirs, entry._replace(made=found))
        return
    lost = ""
    if found is None:
        _forget(dirs, entry)
        if before is Stand.OLDER:
            lost = " The one of an older JobOS was taken out before."
    raise NotDone(f"{said}, and {entry.file} does not have the entry that JobOS gave it.{lost}")


class Taken(NamedTuple):
    """What became of an entry that was to go, in sentences for a person."""

    done: list[str]
    kept: list[str]
    """What JobOS leaves alone, because the person has changed it."""
    left: list[str]
    """What could not be done, each with what the person can do. The entry stays on the list, and
    the next call goes on with it. Beside something `done` it is the list alone that could not be
    changed."""


def take_out(dirs: paths.Dirs, entry: Entry) -> Taken:
    """Take an entry out of the agent's settings and off the list. Prints nothing and raises
    nothing."""
    agent = AGENTS[entry.agent]
    where = in_settings(entry)
    listed = [one.job for one in entries(dirs) if one.agent == entry.agent]
    try:
        before = stand(dirs, entry)
        if before is Stand.OTHER:
            return Taken([], [_of_another(entry)], [])
        if before is not Stand.NONE:
            said = agent.take(Path(entry.file), entry.name)
            if stand(dirs, entry) is not Stand.NONE:
                raise NotDone(f"{said}, and the entry is still there.")
    except (NotDone, Unexpected, OSError) as error:
        return Taken([], [], [_not_out(entry, "could not", _why(entry, error))])
    try:
        _forget(dirs, entry)
        left = []
    except (NotDone, OSError) as error:
        left = [f"JobOS's list of its entries still has `{entry.name}`. {_why(entry, error)}"]
    if before is Stand.NONE and entry.job in listed:
        return Taken([f"There was no entry `{entry.name}` any more in {where}."], [], left)
    if before is Stand.NONE:
        # A slip in the name: the agent goes on with what is entered, and the person has to know.
        others = f" JobOS has entered {_in_a_row(listed, 'and')} there." if listed else ""
        return Taken([f"There is no entry `{entry.name}` in {where}.{others}"], [], left)
    return Taken([f"The entry `{entry.name}` is out of {where}. {_capital(agent.name)} has the "
                  "tools of JobOS until it is started anew."], [], left)


class Entered(NamedTuple):
    """What becomes of the entries of the list when JobOS is removed. Those that stay are in
    sentences, which say why and how a person takes the entry out."""

    goes: list[Entry]
    kept: list[str]
    """Those that the person has changed or that start another JobOS."""
    left: list[str]
    """Those that JobOS cannot take out, and that the list does not tell all (`not_all`)."""
    theirs: list[Entry]
    """Those among the kept that another JobOS with this home made, which finds them by the same
    list."""


def entered(dirs: paths.Dirs) -> Entered:
    """What the removal of JobOS does with the entries of the list, for a plan that a person reads
    before they agree. It looks into the settings and changes nothing. An entry that is no longer
    there is in none of these lists."""
    found = Entered([], [], [], [])
    if why := not_all(dirs):
        found.left.append(why)
    for entry in entries(dirs):
        agent = AGENTS[entry.agent]
        why = agent.unable()
        try:
            now = stand(dirs, entry)
        except (Unexpected, OSError) as error:
            now, why = None, _why(entry, error)
        theirs = another(entry) if now in (Stand.OLDER, Stand.OTHER) else None
        if theirs:
            found.theirs.append(entry)
        if now is Stand.OTHER:
            found.kept.append(_of_another(entry))
        elif theirs:
            found.kept.append(f"The entry `{entry.name}` in {in_settings(entry)}, starts another "
                              f"JobOS, that of {theirs}, and stays for that one. To take it out, "
                              f"{agent.by_hand(entry.name, entry.file)}.")
        elif now is not Stand.NONE:
            if why:
                found.left.append(_not_out(entry, "cannot", why))
            else:
                found.goes.append(entry)
    return found


def refresh(dirs: paths.Dirs, entry: Entry) -> str:
    """Have an entry of the list start this JobOS, and return the sentence to print about it. One
    that starts another JobOS or that the person has changed is left as it is, and one that they
    have taken out is taken off the list. Raises `NotDone` where it cannot be told or changed."""
    try:
        before = stand(dirs, entry)
        if before is Stand.OLDER and (theirs := another(entry)):
            return (f"The entry `{entry.name}` in {entry.file} starts another JobOS, that of "
                    f"{theirs}, so the update leaves it as it is. `jobos connect {entry.job} "
                    f"{entry.agent}` of this JobOS takes it over.")
        if before is Stand.OLDER:
            enter(dirs, entry)
        elif before is Stand.NONE:
            _forget(dirs, entry)
    except (Unexpected, OSError) as error:
        raise NotDone(_why(entry, error)) from None
    what, name = f"The entry `{entry.name}`", AGENTS[entry.agent].name
    return {
        Stand.CURRENT: f"{what} in the settings of {name} starts this JobOS. A session that is "
                       "open has it once it is started anew.",
        Stand.OLDER: f"{what} in {entry.file} was written anew, because it started JobOS in "
                     f"another way. {_capital(name)} has this JobOS once it is started anew.",
        Stand.OTHER: f"{what} in {entry.file} was changed since JobOS made it, and is left as it "
                     f"is. `jobos mcp {entry.job}` prints what it has to start now.",
        Stand.NONE: f"{what} is no longer in {entry.file}, so JobOS has taken it off its list.",
    }[before]


def told(dirs: paths.Dirs) -> str:
    """Which jobs JobOS has entered into which agents, in a sentence for the status of this
    computer. It goes by the list alone. Empty where nothing is entered."""
    into: dict[str, dict[str, None]] = {}       # names, each once, in the order of the list
    for entry in entries(dirs):
        into.setdefault(entry.job, {})[AGENTS[entry.agent].name] = None
    if not into:
        return ""
    *before, last = (f"the job {job} into {_in_a_row([*names], 'and')}"
                     for job, names in sorted(into.items()))
    jobs = f"{', '.join(before)}, and {last}" if before else last
    return f"JobOS has entered {jobs}. `jobos connect` says how these entries stand."


def in_settings(entry: Entry) -> str:
    """Where an entry is, as a part of a sentence."""
    return f"the settings of {AGENTS[entry.agent].name}, {entry.file}"


def _not_out(entry: Entry, could: str, why: str) -> str:
    """That an entry stays although it is JobOS's, why, and how a person takes it out."""
    return (f"The entry `{entry.name}` {could} be taken out of {in_settings(entry)}. {why} To take "
            f"it out yourself, {AGENTS[entry.agent].by_hand(entry.name, entry.file)}.")


def _of_another(entry: Entry) -> str:
    agent = AGENTS[entry.agent]
    return (f"{_capital(agent.name)} has an entry `{entry.name}` in {entry.file} that this JobOS "
            "did not make, or that was changed since. It is left alone. To take it out, "
            f"{agent.by_hand(entry.name, entry.file)}.")


def _why(entry: Entry, error: Exception) -> str:
    """What kept JobOS from an agent's settings, as a sentence."""
    if isinstance(error, Unexpected):
        return (f"{entry.file} is not as {AGENTS[entry.agent].name} keeps its settings: {error}, "
                "so it is left alone.")
    if isinstance(error, OSError):
        return f"{paths.refused(error) or error.strerror or error}."
    return str(error)


# -- the commands ----------------------------------------------------------------------------

def add_parsers(commands: argparse._SubParsersAction) -> None:
    """Register `jobos connect` and `jobos disconnect`."""
    known = f"the agent: {_in_a_row(list(AGENTS), 'or')}"
    connect = commands.add_parser(
        "connect", help="let an AI agent, such as Claude Code or Codex, look into a job's "
                        "recordings",
        description="Enter a job into the settings of an AI agent on this computer, so that the "
                    "agent has the tools that look into the job's recordings. Without a job it "
                    "shows which agents are here and what is entered.")
    connect.add_argument("job", nargs="?", help="the job the agent is to look into")
    connect.add_argument("agent", nargs="?", metavar="AGENT",
                         help=f"{known} (default: you are asked)")
    connect.add_argument("--yes", action="store_true", help="enter the job without the question")
    connect.set_defaults(run=_connect)

    disconnect = commands.add_parser(
        "disconnect", help="take a job out of an AI agent into which `jobos connect` entered it")
    disconnect.add_argument("job", help="the job that was entered")
    disconnect.add_argument("agent", nargs="?", metavar="AGENT",
                            help=f"{known} (default: every one that has the job)")
    disconnect.set_defaults(run=_disconnect)


def _connect(args: argparse.Namespace) -> int:
    from jobos.setup import Terminal

    if args.job is None:
        return _show(paths.dirs())
    if args.agent is not None and args.agent not in AGENTS:
        return _no_such_agent(args)
    try:
        job = which_job.known(args.job)
    except StoreError as error:
        print(f"jobos: {str(error).rstrip('.')}.{_meant(args)}", file=sys.stderr)
        return 1
    terminal = Terminal()
    try:
        agent = AGENTS[args.agent] if args.agent else _chosen(terminal, job)
    except NotDone as error:
        print(f"jobos: {error}", file=sys.stderr)
        return 1
    return give(terminal, job, agent, lambda entry: _agreed(terminal, entry, args.yes))


def give(terminal, job: str, agent: Agent,
         agreed: Callable[[Entry], bool] = lambda entry: True) -> int:
    """Enter a job into an agent, say what came of it and what the person does so that it counts,
    and return the status of the command. `agreed` tells whether the person wants the entry, which
    `jobos setup` has asked before."""
    entry, dirs = of(agent, job), paths.prepare(paths.dirs())
    if agent.hindrance():
        return _to_do_by_hand(entry, agent.hindrance())
    try:
        before = stand(dirs, entry)
        if before is Stand.OTHER:
            print(f"jobos: {_of_another(entry)}", file=sys.stderr)
            return 1
        if before is not Stand.CURRENT and not agreed(entry):
            return 1
        enter(dirs, entry)
    except (NotDone, Unexpected, OSError) as error:
        return _to_do_by_hand(entry, _why(entry, error))
    terminal.say(f"The job {job} is entered in {agent.name}"
                 f"{' already' if before is Stand.CURRENT else ''}, as `{entry.name}` in "
                 f"{entry.file}.")
    terminal.say(agent.anew)
    terminal.say(f"`jobos disconnect {job} {agent.word}` takes it out again.")
    return 0


def _no_such_agent(args: argparse.Namespace) -> int:
    print(f"jobos: JobOS knows no AI agent called {args.agent}. It knows {', '.join(AGENTS)}."
          f"{_meant(args)}", file=sys.stderr)
    return 2


def _meant(args: argparse.Namespace) -> str:
    """What a person can have meant with words that name no job or no agent, as a sentence more:
    the job and the agent in the other order, or to pair a computer."""
    typed = args.job.lower()
    if agents := [word for word in AGENTS if typed in (word, word.partition("-")[0])]:
        job = which_job.only() or "JOB"
        lines = [f"`jobos {args.command} {job} {agent}`" for agent in agents]
        return f" The job comes first, as in {' or '.join(lines)}."
    if any(_FOR_JOIN.fullmatch(word) for word in (args.job, args.agent) if word):
        return " To pair this computer with a server: `jobos client join SERVER CODE`."
    return ""


def _chosen(terminal, job: str) -> Agent:
    """The agent that the person chooses among those that are here. Raises `NotDone` where none is
    here and where nobody has chosen one."""
    here = [agent for agent in AGENTS.values() if agent.is_here()]
    if not here:
        raise NotDone(_none_here(job))
    if len(here) == 1:
        return here[0]
    if not terminal.interactive():
        raise NotDone(f"name the AI agent, as in `jobos connect {job} {here[0].word}`. On this "
                      f"computer are {', '.join(agent.word for agent in here)}.")
    try:
        return here[terminal.choose(f"Which AI agent is to look into the job {job}?",
                                    [_capital(agent.name) for agent in here])]
    except (KeyboardInterrupt, EOFError):
        print()     # below the question
        raise NotDone("no agent was chosen, and nothing was entered.") from None


def _agreed(terminal, entry: Entry, yes: bool) -> bool:
    """Whether the person wants the entry. With `yes` they have said so already."""
    agent = AGENTS[entry.agent]
    plan = (f"JobOS enters the job {entry.job} into {agent.name}, in {entry.file}, and what "
            f"{agent.name} then reads of the job's recordings goes to its AI provider.")
    if yes:
        terminal.say(plan)
        return True
    if not terminal.interactive():
        print(f"jobos: this lets {agent.name} read the recordings of {entry.job}, and nobody is "
              "there to be asked. `--yes` enters the job without the question.", file=sys.stderr)
        return False
    try:
        answer = terminal.line(f"{plan} Go on? [y/N]")
    except (KeyboardInterrupt, EOFError):
        print()
        answer = ""
    if answer.lower() in ("y", "yes"):
        return True
    terminal.say("Nothing was entered.")
    return False


def _to_do_by_hand(entry: Entry, why: str) -> int:
    """Say why JobOS did not enter the job, and print the entry with the place where it belongs."""
    agent = AGENTS[entry.agent]
    print(f"jobos: {why} The job {entry.job} was not entered. To enter it yourself, add this to "
          f"{agent.place()}:", file=sys.stderr, flush=True)
    print(agent.shown(entry))
    return 1


def _none_here(job: str) -> str:
    return (f"none of the AI agents that JobOS knows was found on this computer: {EVERY_ONE}. "
            f"`jobos mcp {job}` prints the entry for another one.")


def _disconnect(args: argparse.Namespace) -> int:
    if args.agent is not None and args.agent not in AGENTS:
        return _no_such_agent(args)
    dirs = paths.dirs()
    every_one = entries(dirs)
    if all(one.job != args.job for one in every_one):
        # It can be the name of the job. Where the records cannot say, or are gone, it stays what it
        # is: an entry is taken out without them.
        args.job = which_job.found(args.job) or args.job
    known = [one for one in every_one if one.job == args.job and args.agent in (None, one.agent)]
    if not known and args.agent:
        # One that a person put in, or that JobOS no longer knows of, goes as well where it is as
        # JobOS makes it.
        agent = AGENTS[args.agent]
        if agent.file() is None:
            print(f"jobos: {agent.hindrance()} To take the job {args.job} out yourself, "
                  f"{agent.by_hand(f'jobos-{args.job}', agent.place())}.", file=sys.stderr)
            return 1
        known = [of(agent, args.job)]
    if not known and (why := not_all(dirs)):
        print(f"jobos: {why}", file=sys.stderr)
        return 1
    if not known:
        jobs = ", ".join(sorted({one.job for one in every_one}))
        print(f"JobOS has entered the job {args.job} into no AI agent."
              f"{f' It has entered {jobs}.' if jobs else ''}")
        return 0
    status = 0
    for entry in known:
        done, kept, left = take_out(dirs, entry)
        for sentence in done:
            print(sentence, flush=True)
        for sentence in (*kept, *left):
            print(f"jobos: {sentence}", file=sys.stderr, flush=True)
            status = 1
    return status


def _show(dirs: paths.Dirs) -> int:
    """Say which agents are here and what is entered in each, an entry on a line."""
    known, lines = entries(dirs), []
    if why := not_all(dirs):
        print(f"jobos: {why}", file=sys.stderr, flush=True)
    for agent in AGENTS.values():
        own = [_standing(dirs, one) for one in known if one.agent == agent.word]
        lines += [f"  {agent.word:{max(map(len, AGENTS))}}  {_capital(agent.name)}: {said}"
                  for said in own or ["nothing entered"] * agent.is_here()]
    if not lines:
        print(_capital(_none_here("JOB")))
        return 0
    print("The AI agents of this computer, and the jobs that JobOS has entered in them:")
    print("\n".join(lines))
    print("`jobos connect JOB AGENT` enters a job, and `jobos disconnect JOB AGENT` takes it out.")
    return 0


def _standing(dirs: paths.Dirs, entry: Entry) -> str:
    """How an entry stands, as a part of a sentence."""
    try:
        before = stand(dirs, entry)
        now = {Stand.CURRENT: "", Stand.OLDER: ", from an older JobOS",
               Stand.OTHER: ", changed since JobOS entered it",
               Stand.NONE: ", which is no longer there"}[before]
        if before is Stand.OLDER and another(entry):
            now = ", which starts another JobOS"
    except Unexpected as error:
        now = f", which cannot be read now, because {error}"
    except OSError as error:
        now = f", which cannot be read now: {error.strerror or error}"
    return f"{entry.job} in {entry.file}{now}"
