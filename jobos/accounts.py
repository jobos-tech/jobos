"""The account that a Hermes agent answers on: `jobos hermes account`.

An agent answers only with an account at a provider of models. A person can have an API key there,
which is charged by use, or pay for a plan, such as ChatGPT Plus. Which of the two an agent uses
is easy to get wrong: Hermes takes an API key that it finds before a plan, and offers two roads
for a Claude plan, on one of which the plan does not pay.

JobOS starts the programs that know and says what they answer: Hermes's own command, and for Claude
also the program of its makers. It does not speak with a provider itself, opens no file in which
a program keeps a sign-in, and has no password and no token at any time. What a program prints is
passed on without the words that could be one (`_shown`).

Everything in which the plans differ stands in the tables below, and no other code names a
provider. The sentences on an account are made here and nowhere else.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable
from concurrent import futures
from functools import partial
from pathlib import Path
from typing import Any, NamedTuple

from jobos import files, hermes, paths, programs, setup
from jobos.hermes import HermesFailed

WINDOWS = files.WINDOWS


class Plan(NamedTuple):
    """A plan that a person pays for, and the provider that answers on it in Hermes."""
    word: str                   # what a person types for it
    name: str
    provider: str               # Hermes's name of the provider
    begins_with: str            # the model that an agent is given which has none for this plan
    hosts: tuple[str, ...]      # where a person signs in: these hosts and what is below them


PLANS: dict[str, Plan] = {plan.word: plan for plan in (
    Plan("chatgpt", "ChatGPT", "openai-codex", "gpt-6-sol", ("openai.com",)),
    Plan("claude", "Claude", "claude-subscription-directsdk-experimental", "sonnet",
         ("claude.com", "claude.ai", "anthropic.com")),
    Plan("grok", "Grok", "xai-oauth", "grok-4.6", ("x.ai",)))}
"""The plans, by their words and in the order in which they are shown."""

CLAUDE = PLANS["claude"]

CLAUDE_SETTINGS = f"plugins.entries.{CLAUDE.provider}.settings"
"""Where an agent's settings hold those of the plugin with which Hermes answers on a Claude plan."""

WITHOUT_LIMITS = {"grok": "xAI does not tell Hermes the plan or its limits."}
"""The plans of which Hermes cannot ask how much is used, and what is said of each."""

BY_USE = {"anthropic": CLAUDE}
"""Providers of Hermes that take a sign-in to a plan and are charged by use all the same, each
with the plan that would pay on its own road."""

KINDS = {"api_key": "an API key", "api_key_helper": "a program that hands out API keys",
         "third_party": "another company's cloud"}
"""How Claude's program can be signed in so that it is charged by use, by its own words."""

HOME_PLACES = (".local/bin", ".claude/local", "bin", ".npm-global/bin", ".bun/bin", ".volta/bin",
               ".local/share/mise/command-wrappers/bin", ".local/share/mise/shims",
               ".asdf/shims", ".nix-profile/bin")
SYSTEM_PLACES = ("/opt/homebrew/bin", "/usr/local/bin")
"""Where Hermes's plugin looks for Claude's program after the `PATH`: below the person's home, and
in the system but for Windows. A program that is somewhere else is not there for an agent."""

ASK_SECONDS = 20
"""How long a program has to say what is signed in. Several are asked for one answer, and one that
does not answer costs its part of the answer and no more."""

SIDE_BY_SIDE = 4
"""How many programs are asked at once. Each is a whole start of Hermes."""

LONGEST = 300
"""How much of a line that a program printed is passed on."""


class Agent(NamedTuple):
    profile: str | None         # None for the default agent
    home: Path
    job: str | None


class Stopped(Exception):
    """Why an agent cannot be signed in. `word` says it for a program, `text` for a person and
    without a command that would stand alone, and `command` is that one, or empty. As a text it
    is the whole of it, as the command says it."""

    def __init__(self, word: str, text: str, command: str = "", whole: str = ""):
        super().__init__(whole or f"{text} {command}".rstrip())
        self.word, self.text, self.command = word, text, command


def add_parsers(actions: argparse._SubParsersAction) -> None:
    """Add the commands on an agent's account to those of `jobos hermes`."""
    account = actions.add_parser("account", help="show which account each Hermes agent runs on")
    _add_profile(account, "every agent that JobOS was installed for")
    account.set_defaults(run=_account)


def _add_profile(parser: argparse.ArgumentParser, otherwise: str) -> None:
    parser.add_argument("--profile", metavar="NAME",
                        help=f"the agent, as `hermes -p NAME` selects it (default: {otherwise})")


def _command(words: str, profile: str | None) -> str:
    """A command of `jobos hermes` for the agent of this profile, as a person writes it."""
    return f"jobos hermes {words}{f' --profile {profile}' if profile else ''}"


# What the programs are asked


def hermes_command() -> list[str] | None:
    """The `hermes` command of this computer, or None where there is none.

    It is looked for on the `PATH` first, and then where Hermes's installers put it: a server
    that is started at login has a short `PATH`, without the directories of the person."""
    found = hermes.program()
    if found:
        return found
    places = [Path.home() / ".local/bin"]
    if WINDOWS and os.environ.get("LOCALAPPDATA"):
        places.append(Path(os.environ["LOCALAPPDATA"], "hermes", "bin"))
    at = shutil.which("hermes", path=os.pathsep.join(map(str, places)))
    return [at] if at else None


def _environment() -> dict[str, str]:
    """The environment of a program. The name of the account that runs JobOS is put in where it is
    missing, as it can be for a server that is started at login: Claude's program then says that
    nobody is signed in."""
    env = dict(os.environ)
    if not WINDOWS:
        import pwd
        for name in ("USER", "LOGNAME"):
            if not env.get(name):
                try:
                    env[name] = pwd.getpwuid(os.getuid()).pw_name
                except KeyError:        # the system knows the account by its number alone
                    pass
    return env


def _run(command: list[str], env: dict[str, str], seconds: float) -> subprocess.CompletedProcess:
    """Run a program that asks nothing, and return what it said. Hermes and Claude's program
    write UTF-8 on every system."""
    return subprocess.run(command, env=env, stdin=subprocess.DEVNULL, capture_output=True,
                          encoding="utf-8", errors="replace", timeout=seconds, **programs.quiet())


def _shown(text: str) -> str:
    """`text` without what could be a key or a token: a word of forty characters and more that is
    no address is one, and three points stand in its place."""
    return re.sub(r"\S{40,}", lambda word: word[0] if word[0].startswith("https://") else "...",
                  text)


def _line(said: str) -> str:
    """The last line of what a program printed, as it is passed on."""
    lines = [line.strip() for line in said.splitlines() if line.strip()]
    return _shown(lines[-1].rstrip(" ."))[:LONGEST] if lines else "it said nothing"


def _json(said: str) -> Any:
    """The JSON that a program printed, behind the lines that can stand before it. None where
    there is none."""
    for found in re.finditer(r"^[\[{]", said, re.MULTILINE):
        try:
            return json.JSONDecoder().raw_decode(said, found.start())[0]
        except ValueError:
            continue
    return None


class _Hermes(hermes.Hermes):
    """The `hermes` command for one agent. Each question has `seconds`, and an error passes on no
    more than `_line` does."""

    def __init__(self, command: list[str], profile: str | None, seconds: float = 180):
        super().__init__(command, profile)
        self.seconds = seconds

    def ask(self, *words: str) -> str:
        try:
            done = _run(self.command + list(words), _environment(), self.seconds)
        except subprocess.TimeoutExpired:
            raise HermesFailed(words, f"it did not answer within {self.seconds} seconds") from None
        except OSError as error:
            raise HermesFailed(words, str(paths.refused(error) or error)) from None
        if done.returncode != 0:
            raise HermesFailed(words, _line(done.stderr if done.stderr.strip() else done.stdout),
                               done.stdout + done.stderr)
        return done.stdout


def _why(error: HermesFailed) -> str:
    """What Hermes said when a question failed, without the words of the question."""
    return str(error).partition("` failed: ")[2]


def _name(agent: Agent) -> str:
    """The name by which Hermes is asked for this agent. `hermes` without a name can mean another
    agent by now, because `hermes profile use` changes that."""
    return hermes._name({"home": str(agent.home), "profile": agent.profile})


def _side_by_side(questions: list[Callable[[], Any]]) -> list[Any]:
    """The answers to several questions, which are asked at the same time."""
    with futures.ThreadPoolExecutor(SIDE_BY_SIDE) as pool:
        return [each.result() for each in [pool.submit(question) for question in questions]]


class _Now(NamedTuple):
    """What an agent's settings say of who answers. Of a setting that is not there, nothing."""
    provider: str
    model: str
    steps_in: tuple[str, ...]   # the providers that Hermes goes on with where this one fails


def _now(asked: _Hermes) -> _Now:
    """The settings are asked one by one, and never the whole of `model`: an address or a key can
    stand in it. Of the entries that Hermes goes on with, the name of the provider is read."""
    keys = ("model.provider", "model.default", "fallback_providers", "fallback_model")
    provider, model, *others = _side_by_side([partial(asked.setting, key) for key in keys])
    provider = str(provider or "")
    entries = [entry for found in others
               for entry in (found if isinstance(found, list) else [found])]
    names = [str(entry["provider"]) for entry in entries
             if isinstance(entry, dict) and entry.get("provider")]
    return _Now("" if provider == "auto" else provider, str(model or ""),
                tuple(dict.fromkeys(name for name in names if name != provider)))


class _Held(NamedTuple):
    """What holds for one plan in one agent. The state is one of `signed_in`, `signed_out`,
    `by_use`, `no_program` and `not_told`."""
    state: str
    who: str = ""               # the e-mail address of the account, where one is known
    plan: str = ""              # what the provider calls the plan, where that is known
    why: str = ""               # why it is signed out or not told, or by what it is charged
    row: str = ""               # the number of a stored API key in Hermes's list
    used: tuple[tuple[str, float], ...] = ()    # each limit of the plan, with its used part
    besides: tuple[str, ...] = ()               # Hermes's lines on credits and on extra usage
    untold: str = ""            # why the limits could not be asked


def _holds(asked: _Hermes, plan: Plan, limits: bool = True) -> _Held:
    """What holds for a plan, by the word of Hermes: it is Hermes that will use the sign-in.
    Raises `HermesFailed` where it does not say."""
    words = ("auth", "status", plan.provider)
    lines = asked.ask(*words).splitlines()
    said = next((line.partition(":")[2].strip() for line in lines
                 if line.startswith(f"{plan.provider}:")), None)
    if said is None:
        raise HermesFailed(words, f"it did not say who is signed in: {_line(chr(10).join(lines))}")
    held = (_claude_holds(asked, said, lines) if plan is CLAUDE
            else _device_holds(asked, plan, said))
    if limits and held.state == "signed_in" and plan.word not in WITHOUT_LIMITS:
        held = _with_limits(asked, plan, held)
    return held


def _holds_or_why(asked: _Hermes, plan: Plan) -> _Held:
    try:
        return _holds(asked, plan)
    except HermesFailed as error:
        return _Held("not_told", why=_why(error))


def _reason(said: str) -> str:
    """Why nobody is signed in, from Hermes's own words. What follows the first sentence is a
    command that is not JobOS's."""
    said = said.removeprefix("logged out").strip(" ()")
    return _shown(said.partition(". ")[0])[:LONGEST].rstrip(".")


_ROW = re.compile(r"\s*#(?P<number>\d+)\s+(?P<who>.*?)\s+(?P<kind>\S+)\s+id=\S+ priority=.*?"
                  r"(?P<used>\u2190)?\s*")
"""A sign-in as `hermes auth list` shows it. An arrow marks the one that Hermes uses."""


def _device_holds(asked: _Hermes, plan: Plan, said: str) -> _Held:
    """What holds for a plan whose sign-in Hermes keeps itself."""
    if said != "logged in":
        return _Held("signed_out", why=_reason(said))
    rows = [row for line in asked.ask("auth", "list", plan.provider).splitlines()
            if (row := _ROW.fullmatch(line))]
    row = next((row for row in rows if row["used"]), rows[0] if rows else None)
    if row is None:
        return _Held("signed_in")
    if row["kind"] == "api_key":
        return _Held("by_use", why="an API key", row=row["number"])
    return _Held("signed_in", who=_address(row["who"]))


def _address(name: str) -> str:
    """The name of a sign-in where it is an e-mail address. Hermes makes one up where the provider
    wrote none into the sign-in, and that tells nobody whose it is."""
    return name if re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", name) else ""


def _claude_holds(asked: _Hermes, said: str, lines: list[str]) -> _Held:
    """What holds for Claude. The plugin says in the agent's own environment whether the agent can
    use the sign-in, and Claude's program says whose it is. Where the two differ, the name is of
    another sign-in and is left out."""
    program = _claude()
    told = _claude_says(asked, program) if program else {}
    if found := re.fullmatch(r"signed in(?: \((?:Claude )?(.*)\))?", said):
        own = told.get("loggedIn") is True and not _by_use(told)
        return _Held("signed_in", who=_address(str(told.get("email") or "")) if own else "",
                     plan=found[1] or "")
    if re.match(r"\d+ Claude login", said):         # Hermes changes between several accounts
        used = re.search(r"Requests use '([^']*)'", lines[-1])
        return _Held("signed_in", who=_address(used[1]) if used else "")
    if kind := _by_use(told) or _by_use_in_words(said):
        return _Held("by_use", why=kind)
    if program is None:
        return _Held("no_program", why=_reason(said))
    return _Held("signed_out", why=_reason(said))


def _by_use(told: dict) -> str:
    """With what Claude's program is signed in, where that is charged by use."""
    if told.get("loggedIn") is not True:
        return ""
    cloud = str(told.get("apiProvider") or "firstParty") != "firstParty"
    return KINDS.get(str(told.get("authMethod"))) or (KINDS["third_party"] if cloud else "")


def _by_use_in_words(said: str) -> str:
    """The same from the sentence of the plugin, which sees what is set for the agent alone."""
    if "bills API usage" not in said:
        return ""
    return KINDS["api_key_helper" if "API key helper" in said
                 else "api_key" if "API key" in said else "third_party"]


def _claude() -> str | None:
    """Claude's program, where Hermes finds it too, or None."""
    places = [str(Path.home() / place) for place in HOME_PLACES]
    if not WINDOWS:
        places += SYSTEM_PLACES
    return shutil.which("claude") or shutil.which("claude", path=os.pathsep.join(places))


def _claude_environment(asked: _Hermes) -> dict[str, str]:
    """The environment of Claude's program, as the plugin has it for the agent: without the API
    keys that would go before the plan, and with the directory of the sign-in where the agent is
    set to one of its own. The program's own directory is not named to it, because on a Mac it
    then looks for the sign-in under another name."""
    env = _environment()
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_FOUNDRY_API_KEY"):
        env.pop(name, None)
    own = asked.setting(f"{CLAUDE_SETTINGS}.claude_config_dir")
    if own and (own := Path(str(own)).expanduser()) != Path.home() / ".claude":
        env["CLAUDE_CONFIG_DIR"] = str(own)
    return env


def _claude_says(asked: _Hermes, program: str) -> dict:
    """What Claude's program says of its sign-in, or nothing where it cannot be read. It ends with
    an error where nobody is signed in and says so all the same."""
    try:
        told = _json(_run([program, "auth", "status"], _claude_environment(asked),
                          asked.seconds).stdout)
    except (OSError, subprocess.SubprocessError):
        return {}
    return told if isinstance(told, dict) else {}


def _with_limits(asked: _Hermes, plan: Plan, held: _Held) -> _Held:
    """`held` with how much of the plan is used, and with what the account pays apart from it."""
    try:
        said = asked.ask("usage", "--provider", plan.provider, "--json")
    except HermesFailed as error:
        return held._replace(untold=_why(error))
    told = _json(said)
    if not isinstance(told, dict):
        return held._replace(untold=_line(said))
    used = tuple((str(each.get("label")), float(each["used_percent"]))
                 for each in told.get("windows") or () if isinstance(each, dict)
                 and isinstance(each.get("used_percent"), (int, float)))
    besides = tuple(_shown(str(line)) for line in told.get("details") or ()
                    if re.match(r"(?:Usage c|C)redits |Extra usage: (?!off)", str(line)))
    return held._replace(plan=str(told.get("plan") or held.plan), used=used, besides=besides)


# What is said of it


def _plan_of(now: _Now) -> Plan | None:
    """The plan whose provider an agent is set to, or None."""
    return next((plan for plan in PLANS.values() if plan.provider == now.provider), None)


def _no_claude() -> Stopped:
    """That Hermes finds no program of Claude's, with the line that installs it."""
    install = ("irm https://claude.ai/install.ps1 | iex" if WINDOWS
               else "curl -fsSL https://claude.ai/install.sh | bash")
    shell = " in PowerShell" if WINDOWS else ""
    return Stopped("no_program", (
        "Signing in to Claude needs Claude's own program, and Hermes finds none on this "
        f"computer. Its makers install it{shell} with"), install)


def _charged(plan: Plan, held: _Held, agent: Agent) -> Stopped:
    """That the sign-in which is there is charged by use, and how it is replaced."""
    if plan is not CLAUDE:
        return Stopped("by_use", (
            f"An API key is stored for {plan.name}, which is charged by use and not on a plan."),
            hermes.by_hand(agent.profile, f"auth remove {plan.provider} {held.row}"))
    return Stopped("by_use", (
        f"Claude's program on this computer is signed in with {held.why}, which is charged by use "
        f"and not on a plan.{_where(held)}"), "claude auth login --claudeai")


def _where(held: _Held) -> str:
    """What has to be done before Claude's program can be signed in with a plan, with a blank
    before it. A sign-in with an API key is replaced by the next one, and the others are not."""
    return ("" if held.why == KINDS["api_key"] else " This is set in Claude's settings or in the "
            "environment, and has to be taken out there first.")


def _says(who: str, agent: Agent, now: _Now, held: _Held | None) -> tuple[str, str]:
    """What an agent answers on, as a sentence about `who`, and how that is changed, where there is
    something to change. The second ends in a command, so nothing can follow it."""
    plan = _plan_of(now)
    if not now.provider:
        return (f"{who} has no account set. It answers with whatever Hermes finds, an API key for "
                "example, or not at all.",
                f"To sign it in to a plan: {_command('sign-in', agent.profile)}")
    to_do = ""
    if now.provider in BY_USE:
        right = BY_USE[now.provider]
        said = (f"{who} answers with Hermes's provider {now.provider}. That is charged by use, "
                f"with a {right.name} plan too: the plan pays only on the other road.")
        to_do = f"To take it: {_command(f'sign-in {right.word}', agent.profile)}"
    elif plan is None or held is None:
        said = (f"{who} answers with the provider {now.provider}, which is none of the three plans "
                "that JobOS knows. What it costs is between you and that provider.")
    elif held.state == "signed_in":
        said = (f"{who} answers on your {plan.name} plan{f', {held.plan}' if held.plan else ''}"
                f"{f', as {held.who}' if held.who else ''}")
        said += f"{',' if held.plan or held.who else ''} with the model {now.model}." \
            if now.model else "."
        if plan.word in WITHOUT_LIMITS:
            said += f" {WITHOUT_LIMITS[plan.word]}"
    elif held.state == "by_use":
        charged = _charged(plan, held, agent)
        if plan is CLAUDE:
            said = (f"{who} is set to your {plan.name} plan, but Claude's program is signed in "
                    f"with {held.why}. That is charged by use.{_where(held)}")
            to_do = f"To sign it in with your plan in its place: {charged.command}"
        else:
            said = (f"{who} answers with {held.why} that is stored for {plan.name}. That is "
                    f"charged by use, with a {plan.name} plan too.")
            to_do = f"To take the key out: {charged.command}"
    elif held.state == "not_told":
        said = (f"{who} is set to your {plan.name} plan. Whether it is signed in could not be "
                f"asked: {held.why}.")
    else:
        said = (f"{who} is set to your {plan.name} plan and is signed out"
                f"{f': {held.why}' if held.why else ''}.")
        to_do = f"To sign it in: {_command(f'sign-in {plan.word}', agent.profile)}"
    if not now.model:
        said += (" No model is set, so the daily pass does not run: "
                 f"`{hermes.by_hand(agent.profile, 'model')}` chooses one.")
    if plan is not None:
        said += _steps_in(now)
    return said, to_do


def _steps_in(now: _Now) -> str:
    """That another provider answers where the plan does not, with a blank before it."""
    if not now.steps_in:
        return ""
    return (f" Where the plan does not answer, Hermes goes on with {' or '.join(now.steps_in)}, "
            "which is set for that. It can be charged by use.")


def _untold(held: _Held) -> str:
    return (f" How much of the plan is used could not be asked: {held.untold}."
            if held.untold else "")


def _use(held: _Held) -> str:
    """How much of the plan is used and what is paid apart from it, each with a blank before it."""
    said = _untold(held)
    if held.used:
        limits = ", ".join(f"{label} {round(percent)}%" for label, percent in held.used)
        said += f" Used of the plan's limits: {limits}."
    if held.besides:
        said += f" Apart from the plan: {'. '.join(held.besides)}."
    return said


def _account(args: argparse.Namespace) -> int:
    command = hermes_command()
    if command is None:
        return _no_hermes()
    try:
        agents = _agents(command, args.profile or None)
    except HermesFailed as error:
        print(f"jobos: {error}", file=sys.stderr)
        return 1
    terminal, status = setup.Terminal(), 0
    for number, agent in enumerate(agents):
        if number:
            terminal.say()
        who = f"The Hermes agent at {agent.home}"
        try:
            asked = _Hermes(command, _name(agent), ASK_SECONDS)
            now = _now(asked)
            plan = _plan_of(now)
            held = _holds_or_why(asked, plan) if plan else None
        except HermesFailed as error:
            print(f"jobos: {who} could not be asked: {_why(error)}", file=sys.stderr)
            status = 1
            continue
        said, to_do = _says(f"{who}, which works for {agent.job}," if agent.job else who,
                            agent, now, held)
        if held:
            said += _use(held)
            status = 1 if held.state == "not_told" else status
        terminal.say(f"{said} {to_do}".rstrip())
    return status


NO_HERMES = ("the `hermes` command was not found. Install Hermes Agent first "
             "(https://github.com/NousResearch/hermes-agent), then run this again.")


def _no_hermes() -> int:
    print(f"jobos: {NO_HERMES}", file=sys.stderr)
    return 1


def _agents(command: list[str], profile: str | None) -> list[Agent]:
    """The agent of this name, and without a name every agent that JobOS was installed for. Where
    it was installed for none, the one that `hermes` uses when none is named."""
    known = [] if profile else _known()
    return known or [_agent(command, profile)]


def _known() -> list[Agent]:
    return [Agent(each["profile"], Path(each["home"]), each["job"])
            for each in hermes.known_agents(paths.dirs())]


def _agent(command: list[str], profile: str | None) -> Agent:
    """The agent of this name, or the one that `hermes` uses when none is named."""
    home = _Hermes(command, profile).home()
    job = next((agent.job for agent in _known() if hermes._same(agent.home, home)), None)
    return Agent(profile, home, job)


def has_button(plan: str) -> bool:
    """Whether a page can sign in to this plan on this system.

    ChatGPT and Grok show a code while Hermes waits, and on Windows only a terminal shows it in
    time: Python has no pseudo-terminal there. On a Mac Claude's program keeps its sign-in in the
    keychain, and whether a server that was started at login can read it there has not been tried.
    """
    if sys.platform == "win32":
        return plan == CLAUDE.word
    return sys.platform != "darwin" or plan != CLAUDE.word


def look(agent: Agent) -> dict:
    """What a page shows of an agent: what it answers on, and for each plan whether it is signed in
    and how much of it is used. Nothing is changed by it.

    Raises `Stopped` where there is no `hermes` and `HermesFailed` where Hermes does not say what
    the agent answers with."""
    command = hermes_command()
    if command is None:
        raise Stopped("no_hermes", NO_HERMES)
    asked = _Hermes(command, _name(agent), ASK_SECONDS)
    now = _now(asked)
    held = dict(zip(PLANS.values(), _side_by_side(
        [partial(_holds_or_why, asked, plan) for plan in PLANS.values()])))
    return {"profile": agent.profile, "name": agent.profile or "the default agent",
            "says": " ".join(_says("The agent", agent, now, held.get(_plan_of(now)))).rstrip(),
            "plans": [_block(agent, plan, now, each) for plan, each in held.items()]}


def _block(agent: Agent, plan: Plan, now: _Now, held: _Held) -> dict:
    """What a page shows of one plan."""
    state, command = held.state, _command(f"sign-in {plan.word}", agent.profile)
    if state == "signed_in":
        answers = now.provider == plan.provider
        state = "answers" if answers else state
        text = (f"Signed in{f' as {held.who}' if held.who else ''}"
                f"{f', on the plan {held.plan}' if held.plan else ''}. The agent "
                f"{'answers' if answers else 'does not answer'} on it.{_untold(held)}")
    elif state == "signed_out":
        text = "Not signed in."
    elif state == "not_told":
        text = f"This could not be asked just now: {held.why}."
    else:
        why = _no_claude() if state == "no_program" else _charged(plan, held, agent)
        text, command = why.text, why.command
    return {"plan": plan.word, "name": plan.name, "state": state, "text": text,
            "used": [{"label": label, "percent": percent} for label, percent in held.used],
            "besides": list(held.besides), "button": has_button(plan.word), "command": command}
