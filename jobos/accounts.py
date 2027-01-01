"""The account that a Hermes agent answers on: `jobos hermes sign-in`, `sign-out` and `account`.

An agent answers only with an account at a provider of models. A person can have an API key there,
which is charged by use, or pay for a plan, such as ChatGPT Plus. Which of the two an agent uses
is easy to get wrong: Hermes takes an API key that it finds before a plan, and offers two roads
for a Claude plan, on one of which the plan does not pay.

JobOS starts the programs that know: Hermes's own command, and for Claude also the program of its
makers. They sign in and say whether somebody is signed in. JobOS does not speak with a provider
itself, opens no file in which a program keeps a sign-in, and has no password and no token at any
time. What a program prints is passed on without the words that could be one (`_shown`).

Whose account it is, only Claude's program says. `sign-in` and `account` pass its e-mail address on
to the person at the command. It is written to no file, and a page is not told (`look`, `_who`).

A sign-in alone does not have the agent answer on the plan. So `sign_in` also names the provider
in the agent's settings, asks the agent one question and reads which provider answered. An agent
that gets no answer has the settings again that it had.

Everything in which the plans differ stands in the tables below, and no other code names a
provider. The sentences on an account are made here and nowhere else.
"""

from __future__ import annotations

import argparse
import contextlib
import json
import os
import re
import select
import shlex
import signal
import stat
import subprocess
import sys
import tempfile
import time
import urllib.parse
from collections.abc import Callable, Iterator
from concurrent import futures
from functools import partial
from pathlib import Path
from typing import Any, NamedTuple

from jobos import about, files, hermes, paths, programs, setup, talk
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

CLAUDE_SIGNS_IN = "auth login --claudeai"
"""What Claude's program is told so that it signs in with a plan, and not with an account that is
charged by use."""

CLAUDE_PLUGIN = "claude-subscription-directsdk"
"""The name, in Hermes's catalog, of the plugin with which Hermes answers on a Claude plan. Once it
is installed, it has the name of the provider that it brings."""

CLAUDE_SETTINGS = f"plugins.entries.{CLAUDE.provider}.settings"
"""Where an agent's settings hold those of the plugin."""

PAST_THE_LIMIT = {"allow": "goes on at the price of extra usage",
                  "notify": "goes on at the price of extra usage",
                  "ask": "asks before it goes on at the price of extra usage"}
"""What an agent does past the limit of a Claude plan, by the plugin's setting `extra_usage`. With
any other value it stops there."""

PAID_AS = {"chatgpt": "ChatGPT", "claude": "Claude (Pro, Max or Ultra)",
           "grok": "Grok (SuperGrok or X Premium+)"}
"""The plans as a person knows them who pays for one."""

PLAN_NAMES: dict[str, dict[str, str]] = {
    "chatgpt": {"free": "Free", "go": "Go", "plus": "Plus", "prolite": "Pro 100",
                "pro": "Pro 200", "promax": "Pro 500", "team": "Business",
                "business": "Enterprise", "enterprise": "Enterprise", "edu": "Edu"},
    "claude": {"max_20x": "Ultra", "max_5x": "Max", "max": "Max", "pro": "Pro", "team": "Team",
               "enterprise": "Enterprise"},
    "grok": {}}
"""What each kind of a plan is called, by the word that a sign-in has for it, in small letters.

For ChatGPT these are the names that OpenAI's own program Codex shows for the same words
(`codex-rs/tui/src/subscription.rs` in the repository `openai/codex`). Claude's program says the
kind of a plan, and in a second word which of the Max plans it is: Anthropic calls `max_20x` Ultra.
That `max_5x` is Max is taken from the likeness of the two words. For Grok, Hermes hands on no
word."""

PAGE_OF = {"chatgpt": "OpenAI's", "claude": "Claude's", "grok": "xAI's"}
"""On whose own page a sign-in is approved."""

WITHOUT_LIMITS = {"grok": "xAI does not tell Hermes the plan or its limits."}
WITHOUT_PLAN = {"grok": "xAI does not tell Hermes which plan this is."}
"""The plans of which Hermes cannot ask how much is used or what they are, and what is said of
each."""

BY_USE = {**dict.fromkeys(("openai-api", "openai"), PLANS["chatgpt"]),
          **dict.fromkeys(("anthropic", "claude", "claude-code", "claude-oauth"), CLAUDE),
          **dict.fromkeys(("xai", "x-ai", "x.ai", "grok"), PLANS["grok"])}
"""Hermes's providers for an API key of the makers of a plan, by every name that Hermes takes for
them, each with the plan that would pay on its own road. They are charged by use. So is
`anthropic` where it uses the sign-in of Claude's program."""

OTHER_NAMES = {**dict.fromkeys(("chatgpt", "chatgpt-codex", "codex", "openai_codex"),
                               PLANS["chatgpt"].provider),
               **dict.fromkeys(("grok-oauth", "x-ai-oauth", "xai-grok-oauth"),
                               PLANS["grok"].provider)}
"""The other names that Hermes takes for the provider of a plan, each with its own one. A person can
have typed one into the settings. For the provider of a Claude plan Hermes has none."""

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

SIGN_IN_SECONDS = 15 * 60
"""How long a person has to approve a sign-in. Hermes waits as long for ChatGPT by itself."""

HERMES_SECONDS = 3 * 60
"""How long Hermes has for each question of a sign-in and of a sign-out, as it has in the rest of
JobOS."""

CODE_SECONDS = 60
"""How long Claude's program has to check a code that was typed into a page."""

INSTALL_SECONDS = 2 * 60
"""How long Hermes has to download and install the plugin."""

TRIAL_SECONDS = 3 * 60
"""How long the agent has to answer the one question."""

HALF = 0.5
"""How often, in seconds, it is asked whether a sign-in is to be ended."""

QUIET = 1
"""After how many seconds without a new line those that were not understood are passed on. The
lines with an address and a code come in one go."""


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


class Voice:
    """Who is told what happens during a sign-in, and who answers its questions: a person at a
    terminal, a program that reads what the command prints, or a page. This one hears everything
    in silence and says yes to nothing."""

    terminal: bool = False      # whether the program that signs in gets the terminal itself

    def say(self, text: str) -> None:
        """Take a sentence on what happens, or a line of a program."""

    def choose(self, asks: str, question: str) -> bool:
        """Whether the person says yes to `question`. `asks` is what it is about: `provider`, to
        replace the one that is set, or `plugin`, to install the one that Claude needs."""
        return False

    def place(self, address: str, code: str | None, until: float,
              typed: Callable[[str], None] | None) -> None:
        """Show where the person signs in and the code to enter there. `until` is when the sign-in
        ends by itself, in seconds since 1970. `typed` hands on a code that the provider's page
        shows, and is None where nothing is to be typed."""

    def checking(self) -> None:
        """Take note that the person has nothing to do for now: a code is being checked, or the
        agent is asked its question."""


def add_parsers(actions: argparse._SubParsersAction) -> None:
    """Add the commands on an agent's account to those of `jobos hermes`."""
    sign_in = actions.add_parser(
        "sign-in", help="sign a Hermes agent in to your ChatGPT, Claude or Grok plan")
    sign_in.add_argument("plan", metavar="PLAN", nargs="?", choices=list(PLANS),
                         help="chatgpt, claude or grok (it asks where none is named)")
    _add_profile(sign_in, "the agent that `hermes` uses when none is named")
    sign_in.add_argument("--yes", action="store_true",
                         help="install what the sign-in needs and replace the provider that is "
                              "set, without asking")
    sign_in.set_defaults(run=_sign_in)

    sign_out = actions.add_parser(
        "sign-out", help="sign a Hermes agent out of the plan it is set to")
    sign_out.add_argument("plan", metavar="PLAN", nargs="?", choices=list(PLANS),
                          help="chatgpt, claude or grok (default: the one that the agent is set "
                               "to)")
    _add_profile(sign_out, "the agent that `hermes` uses when none is named")
    sign_out.set_defaults(run=_sign_out)

    account = actions.add_parser(
        "account", help="show what each Hermes agent runs on, and what is used of its plan")
    _add_profile(account, "every agent that JobOS was installed for")
    account.set_defaults(run=_account)


def _add_profile(parser: argparse.ArgumentParser, otherwise: str) -> None:
    parser.add_argument("--profile", metavar="NAME",
                        help=f"the agent, as `hermes -p NAME` selects it (default: {otherwise})")


def _command(words: str, profile: str | None) -> str:
    """A command of `jobos hermes` for the agent of this profile, as a person writes it."""
    return f"jobos hermes {words}{f' --profile {profile}' if profile else ''}"


def hint(asked: hermes.Hermes, profile: str | None) -> None:
    """Say how an agent is signed in to a plan where its settings name no provider. This is said
    after an installation, which has worked also where Hermes does not answer here."""
    try:
        provider = asked.setting("model.provider")
    except HermesFailed:
        return
    if provider in (None, "", "auto"):
        print("No account is set for this agent yet. If you pay for ChatGPT, Claude or Grok, this "
              f"signs it in to that plan: {_command('sign-in', profile)}")


_STORED = re.compile(r"[^\s:]+(?::[^\s:]+)*(?: \(\d+ credentials?\))?:(?:\s|$)")
"""The line with which `hermes auth list` begins what it has for one provider. A notice beside these
has several words before its colon."""


def has_none(asked: hermes.Hermes, provider: str) -> bool:
    """Whether an agent has no account for the runs that Hermes begins by itself, where its settings
    name this provider for them.

    They name none as Hermes comes from its makers, and then it takes what it finds, a sign-in or an
    API key in its environment. So it is asked what that is. Of a provider that is named nothing is
    said here, and nothing where Hermes does not answer."""
    if _taken_for(provider) not in ("", "auto"):
        return False
    try:
        listed = asked.ask("auth", "list")
    except HermesFailed:
        return False
    return not any(map(_STORED.match, listed.splitlines()))


# What the programs are asked


def hermes_command() -> list[str] | None:
    """The `hermes` command of this computer, or None where there is none."""
    return hermes.program()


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


class _Gone(Exception):
    """Whoever wanted the sign-in has ended it."""


def _never() -> bool:
    return False


def _run(command: list[str], env: dict[str, str], seconds: float,
         gone: Callable[[], bool] = _never) -> subprocess.CompletedProcess:
    """Run a program that asks nothing, and return what it said. Hermes and Claude's program
    write UTF-8 on every system. One that takes longer is ended with all that it started:
    `hermes` can be a small program that starts the real one. The same happens where `gone` says
    yes, which is asked every half second. `_Gone` is raised then."""
    until = time.monotonic() + seconds
    with subprocess.Popen(command, env=env, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.PIPE, encoding="utf-8", errors="replace",
                          **talk.own_group(), **programs.of_the_person()) as child:
        try:
            while True:
                with contextlib.suppress(subprocess.TimeoutExpired):
                    out, err = child.communicate(timeout=HALF)
                    break
                if gone():
                    raise _Gone
                if time.monotonic() >= until:
                    raise subprocess.TimeoutExpired(command, seconds)
        except BaseException:
            talk.end_with_all(child)
            raise
    return subprocess.CompletedProcess(command, child.returncode, out, err)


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
    more than `_line` does. While a question is answered, `gone` is asked whether it is to end."""

    def __init__(self, command: list[str], profile: str | None, seconds: float = 0,
                 gone: Callable[[], bool] = _never):
        super().__init__(command, profile)
        self.seconds, self.gone = seconds or HERMES_SECONDS, gone

    def run(self, command: list[str], env: dict[str, str]) -> subprocess.CompletedProcess:
        """Run `hermes`, or a program that is asked beside it, for as long as one question may
        take."""
        return _run(command, env, self.seconds, lambda: self.gone())    # it can change meanwhile

    def ask(self, *words: str) -> str:
        try:
            done = self.run(self.command + list(words), _environment())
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


def _side_by_side(asked: _Hermes, questions: list[Callable[[], Any]]) -> list[Any]:
    """The answers to several questions to Hermes, which are asked at the same time. Ctrl-C ends
    the programs that still answer. Otherwise it would be heard when the last of them is done."""
    with futures.ThreadPoolExecutor(SIDE_BY_SIDE) as pool:
        answers = [pool.submit(question) for question in questions]
        try:
            while futures.wait(answers, HALF).not_done:     # Windows hears Ctrl-C between two waits
                pass
        except BaseException:
            asked.gone = lambda: True
            pool.shutdown(cancel_futures=True)
            raise
    return [each.result() for each in answers]


class _Now(NamedTuple):
    """What an agent's settings say of who answers. Of a setting that is not there, nothing."""
    provider: str               # that of a plan by its own name, whatever was typed
    model: str
    steps_in: tuple[str, ...]   # the providers that Hermes goes on with where this one fails


def _now(asked: _Hermes) -> _Now:
    """The settings are asked one by one, and never the whole of `model`: an address or a key can
    stand in it. Of the entries that Hermes goes on with, the name of the provider is read."""
    keys = ("model.provider", "model.default", "fallback_providers", "fallback_model")
    provider, model, *others = _side_by_side(
        asked, [partial(asked.setting, key) for key in keys])
    provider = _taken_for(provider)
    entries = [entry for found in others
               for entry in (found if isinstance(found, list) else [found])]
    names = [_taken_for(entry["provider"]) for entry in entries
             if isinstance(entry, dict) and entry.get("provider")]
    return _Now("" if provider == "auto" else provider, str(model or ""),
                tuple(dict.fromkeys(name for name in names if name != provider)))


def is_of_a_plan(provider: object) -> bool:
    """Whether `sign-in` leads to the provider that an agent's settings name: to that of a plan, and
    also where they name none. Any other one takes a key or has a sign-in of its own, and
    `hermes model` asks for that."""
    return _taken_for(provider) in {"", "auto", *(plan.provider for plan in PLANS.values())}


def _taken_for(typed: object) -> str:
    """The provider that Hermes takes a name in its settings for. It heeds no capital letters and
    no blanks around the name."""
    name = str(typed or "").strip().lower()
    return OTHER_NAMES.get(name, name)


class _Held(NamedTuple):
    """What holds for one plan in one agent. The state is one of `signed_in`, `signed_out`,
    `by_use`, `no_program` and `not_told`."""
    state: str
    who: str = ""               # the e-mail address of a Claude account, where it is known
    plan: str = ""              # what the plan is called, where that is known (`_called`)
    why: str = ""               # why it is signed out or not told, or by what it is charged
    row: str = ""               # the number of a stored API key in Hermes's list
    used: tuple[tuple[str, float], ...] = ()    # each limit of the plan, with its used part
    besides: tuple[str, ...] = ()               # Hermes's lines on credits and on extra usage
    untold: str = ""            # why the limits could not be asked
    own: str = ""               # the agent's own directory for the sign-in of Claude's program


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


def _holds_or_why(asked: _Hermes, plan: Plan, limits: bool = True) -> _Held:
    try:
        return _holds(asked, plan, limits)
    except HermesFailed as error:
        return _Held("not_told", why=_why(error))


def _reason(said: str) -> str:
    """Why nobody is signed in, from Hermes's own words. What follows the first sentence is a
    command that is not JobOS's."""
    said = said.removeprefix("logged out").strip(" ()")
    return _shown(said.partition(". ")[0])[:LONGEST].rstrip(".")


_ROW = re.compile(r"\s*#(?P<number>\d+)\s+.*?\s+(?P<kind>\S+)\s+id=\S+ priority=.*?"
                  r"(?P<used>\u2190)?\s*")
"""A sign-in as `hermes auth list` shows it. An arrow marks the one that Hermes uses."""


def _device_holds(asked: _Hermes, plan: Plan, said: str) -> _Held:
    """What holds for a plan whose sign-in Hermes keeps itself. Hermes does not say whose account
    it is. It names a sign-in after an e-mail address in the provider's token, and where it finds
    none there, as with both of these plans, it makes up a name such as `openai-codex-oauth-1`."""
    if said != "logged in":
        return _Held("signed_out", why=_reason(said))
    rows = [row for line in asked.ask("auth", "list", plan.provider).splitlines()
            if (row := _ROW.fullmatch(line))]
    row = next((row for row in rows if row["used"]), rows[0] if rows else None)
    if row is not None and row["kind"] == "api_key":
        return _Held("by_use", why="an API key", row=row["number"])
    return _Held("signed_in")


def _address(name: str) -> str:
    """The name of a Claude sign-in where it is an e-mail address. In the plugin's list of several
    accounts it can be another one, such as `main`, and that tells nobody whose it is."""
    return name if re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", name) else ""


def _called(plan: Plan, word: object) -> str:
    """What a kind of this plan is called, or nothing where a program has no word for it. A word
    that is not in the table is no name, so it stands in quotes. Hermes writes such a word with
    capitals, and they are taken off again."""
    word = str(word or "").strip().lower()
    return PLAN_NAMES[plan.word].get(word, f'"{word}"') if word else ""


def _claude_holds(asked: _Hermes, said: str, lines: list[str]) -> _Held:
    """What holds for Claude. The plugin says in the agent's own environment whether the agent can
    use the sign-in, and Claude's program says whose it is and which of the Max plans it is on.
    Where the two differ, that is of another sign-in and is left out."""
    program = _claude()
    own = _own_directory(asked) if program else ""
    told = _claude_says(program, own, asked) if program else {}
    if found := re.fullmatch(r"signed in(?: \((?:Claude )?(.*)\))?", said):
        if told.get("loggedIn") is not True or _by_use(told):
            told = {}
        tier = PLAN_NAMES[CLAUDE.word].get(str(told.get("planTier")).lower())
        return _Held("signed_in", who=_address(str(told.get("email") or "")),
                     plan=tier or _called(CLAUDE, found[1]))
    if re.match(r"\d+ Claude login", said):         # Hermes changes between several accounts
        used = re.search(r"Requests use '([^']*)'", lines[-1])
        return _Held("signed_in", who=_address(used[1]) if used else "")
    if kind := _by_use(told) or _by_use_in_words(said):
        return _Held("by_use", why=kind, own=own)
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
    return programs.which("claude") or programs.which("claude", os.pathsep.join(places))


def _claude_of_npm(gone: Callable[[], bool] = _never) -> str | None:
    """Claude's program where npm keeps what it installs for a whole account, or None. Hermes does
    not look there, and it does not let the place be set by its own command either."""
    npm = programs.which("npm")
    if npm is None:
        return None
    try:
        said = _run([npm, "prefix", "-g"], _environment(), ASK_SECONDS, gone).stdout.split("\n")
    except (OSError, subprocess.SubprocessError):
        return None
    prefix = next((line.strip() for line in reversed(said) if line.strip()), "")
    if not os.path.isabs(prefix):
        return None
    return programs.which("claude", prefix if WINDOWS else os.path.join(prefix, "bin"))


def _own_directory(asked: _Hermes) -> str:
    """The directory of its own in which an agent has Claude's program keep the sign-in, or
    nothing where it is set to none or to the program's usual one. That one is not named to the
    program: on a Mac it then looks for the sign-in under another name."""
    usual = Path.home() / ".claude"
    own = asked.setting(f"{CLAUDE_SETTINGS}.claude_config_dir")
    own = Path(str(own)).expanduser() if own else usual
    return "" if own == usual else str(own)


def _claude_environment(own: str) -> dict[str, str]:
    """The environment of Claude's program, as the plugin has it for the agent: without the API
    keys that would go before the plan, and with the agent's own directory where it has one."""
    env = _environment()
    for name in ("ANTHROPIC_API_KEY", "ANTHROPIC_AUTH_TOKEN", "ANTHROPIC_FOUNDRY_API_KEY"):
        env.pop(name, None)
    if own:
        env["CLAUDE_CONFIG_DIR"] = own
    return env


def _claude_by_hand(own: str, words: str) -> str:
    """A command of Claude's program as a person types it for this agent. Without the agent's own
    directory it would act on the sign-in that Claude Code uses."""
    if not own:
        return f"claude {words}"
    return (f"$env:CLAUDE_CONFIG_DIR = {about.for_powershell(own)}; claude {words}" if WINDOWS
            else f"CLAUDE_CONFIG_DIR={shlex.quote(own)} claude {words}")


def _claude_says(program: str, own: str, asked: _Hermes) -> dict:
    """What Claude's program says of its sign-in, or nothing where it cannot be read. It ends with
    an error where nobody is signed in and says so all the same."""
    try:
        told = _json(asked.run([program, "auth", "status"], _claude_environment(own)).stdout)
    except (OSError, subprocess.SubprocessError):
        return {}
    return told if isinstance(told, dict) else {}


def _with_limits(asked: _Hermes, plan: Plan, held: _Held) -> _Held:
    """`held` with how much of the plan is used, and with what the account pays apart from it. Only
    the limits that the provider gave are there: OpenAI can leave out the one of the session. Where
    none could be asked, Hermes can end well all the same and give the reason in their place."""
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
    untold = told.get("unavailable_reason")
    return held._replace(plan=held.plan or _called(plan, told.get("plan")), used=used,
                         besides=besides, untold=_line(str(untold)) if untold else "")


# What is said of it


def _plan_of(now: _Now) -> Plan | None:
    """The plan whose provider an agent is set to, or None."""
    return next((plan for plan in PLANS.values() if plan.provider == now.provider), None)


def _no_claude(again: str = "", gone: Callable[[], bool] = _never) -> Stopped:
    """That Hermes finds no program of Claude's, with the line that installs it. One that npm put
    into a directory of its own is named, so that a person who has just installed it knows why it
    counts for nothing."""
    install = ("irm https://claude.ai/install.ps1 | iex" if WINDOWS
               else "curl -fsSL https://claude.ai/install.sh | bash")
    if at := _claude_of_npm(gone):
        text = (f"Claude's program is at {at}, where npm put it. Hermes does not look there, so "
                "the agent would not find it. This installs it where Hermes looks"
                f"{', in PowerShell' if WINDOWS else ''}:")
    else:
        text = ("Signing in to Claude needs Claude's own program, and Hermes finds none on this "
                f"computer. Its makers install it{' in PowerShell' if WINDOWS else ''} with")
    return Stopped("no_program", text, install,
                   f"{text}\n  {install}\nThen run this again: {again}")


def _charged(plan: Plan, held: _Held, agent: Agent) -> tuple[str, str, str]:
    """That the sign-in which is there is charged by use, the words for how it is replaced, and
    the command that does it."""
    if plan is not CLAUDE:
        return (f"An API key is stored for {plan.name}, which is charged by use and not on a plan.",
                "To take the key out:",
                hermes.by_hand(agent.profile, f"auth remove {plan.provider} {held.row}"))
    return (f"Claude's program on this computer is signed in with {held.why}, which is charged by "
            f"use and not on a plan.{_where(held)}",
            "To sign it in with your plan in its place:",
            _claude_by_hand(held.own, CLAUDE_SIGNS_IN))


def _where(held: _Held) -> str:
    """What has to be done before Claude's program can be signed in with a plan, with a blank
    before it. A sign-in with an API key is replaced by the next one, and the others are not."""
    return ("" if held.why == KINDS["api_key"] else " This is set in Claude's settings or in the "
            "environment, and has to be taken out there first.")


def _says(who: str, agent: Agent, now: _Now, held: _Held | None) -> tuple[str, str]:
    """What an agent is set to and whether it is signed in there, as a sentence about `who`, and
    how that is changed, where there is something to change. The second ends in a command, so
    nothing can follow it.

    That the agent answers is said by a sign-in alone, which has asked it. A provider that is set
    can have no key or refuse the plan, and then the agent is silent."""
    plan = _plan_of(now)
    if not now.provider:
        return (f"{who} has no account set. It answers with whatever Hermes finds, an API key for "
                "example, or not at all.",
                f"To sign it in to a plan: {_command('sign-in', agent.profile)}")
    to_do = ""
    if now.provider in BY_USE:
        right = BY_USE[now.provider]
        said = (f"{who} is set to Hermes's provider {now.provider}. That is charged by use, with "
                f"a {right.name} plan too: the plan pays only on the other road.")
        to_do = f"To take it: {_command(f'sign-in {right.word}', agent.profile)}"
    elif plan is None or held is None:
        said = (f"{who} is set to the provider {now.provider}, which is none of the three plans "
                "that JobOS knows. What it costs is between you and that provider.")
    elif held.state == "signed_in":
        said = (f"{who} is set to your {plan.name} plan{f', {held.plan}' if held.plan else ''}"
                f"{f', with the model {now.model}' if now.model else ''}"
                f"{',' if held.plan or now.model else ''} and is signed in"
                f"{f' as {held.who}' if held.who else ''}.")
        if plan.word in WITHOUT_LIMITS:
            said += f" {WITHOUT_LIMITS[plan.word]}"
    elif held.state == "by_use":
        _, to_do, command = _charged(plan, held, agent)
        to_do = f"{to_do} `{command}`"
        if plan is CLAUDE:
            said = (f"{who} is set to your {plan.name} plan, but Claude's program is signed in "
                    f"with {held.why}. That is charged by use.{_where(held)}")
        else:
            said = (f"{who} is set to your {plan.name} plan, but {held.why} is stored for it. "
                    f"That is charged by use, with a {plan.name} plan too.")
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

    ChatGPT and Grok show a code while Hermes waits. On Windows Python has no pseudo-terminal, and
    whether the code comes through a pipe in time there has not been tried. On a Mac Claude's
    program keeps its sign-in in the keychain, and whether a server that was started at login can
    read it there has not been tried either.
    """
    if sys.platform == "win32":
        return plan == CLAUDE.word
    return sys.platform != "darwin" or plan != CLAUDE.word


def look(agent: Agent) -> dict:
    """What a page shows of an agent: what it is set to, and for each plan whether it is signed in
    and how much of it is used. Whose account it is, is not in it. Nothing is changed by it.

    Raises `Stopped` where there is no `hermes` and `HermesFailed` where Hermes does not say what
    the agent is set to."""
    command = hermes_command()
    if command is None:
        raise Stopped("no_hermes", NO_HERMES)
    asked = _Hermes(command, _name(agent), ASK_SECONDS)
    now = _now(asked)
    held = {plan: each._replace(who="") for plan, each in zip(PLANS.values(), _side_by_side(
        asked, [partial(_holds_or_why, asked, plan) for plan in PLANS.values()]))}
    return {"profile": agent.profile, "name": agent.profile or "the default agent",
            "says": " ".join(_says("The agent", agent, now, held.get(_plan_of(now)))).rstrip(),
            "plans": [_block(agent, plan, now, each) for plan, each in held.items()]}


def _block(agent: Agent, plan: Plan, now: _Now, held: _Held) -> dict:
    """What a page shows of one plan."""
    state, command = held.state, _command(f"sign-in {plan.word}", agent.profile)
    if state == "signed_in":
        is_set = now.provider == plan.provider
        state = "answers" if is_set else state
        text = (f"Signed in{f', on the plan {held.plan}' if held.plan else ''}. The agent is "
                f"{'' if is_set else 'not '}set to it.{_untold(held)}")
    elif state == "signed_out":
        text = "Not signed in."
    elif state == "not_told":
        text = f"This could not be asked just now: {held.why}."
    elif state == "by_use":
        text, _, command = _charged(plan, held, agent)
    else:
        missing = _no_claude()
        text, command = missing.text, missing.command
    return {"plan": plan.word, "name": plan.name, "state": state, "text": text,
            "used": [{"label": label, "percent": percent} for label, percent in held.used],
            "besides": list(held.besides), "button": has_button(plan.word), "command": command}


# Signing in


ASKED = "Answer with the word ready."

_ADDRESS = re.compile(r"https://[^\s\"'<>`]+")
_CODE = re.compile(r"[Ee]nter (?:this )?code:\s*([A-Za-z0-9-]{4,20})(?=\s|$)")
"""The code that a person enters at the provider, behind the words with which Hermes shows it."""

CANCELED = "The sign-in was canceled."
UNCHANGED = "Nothing was changed."
LEFT = "The agent is left as it was."
WITHOUT_PLUGIN = "Without the plugin Hermes has no road on which a Claude plan pays."


def sign_in(agent: Agent, plan: str, voice: Voice, gone: Callable[[], bool]) -> str:
    """Sign an agent in to a plan for a page, have it answer there, and return the sentences that
    say so. Raises `Stopped` where it ends otherwise.

    `voice` is told what happens and asked for what the person has to decide. `gone` is asked
    every half second, and where it says yes everything that was started is ended and what was
    written is taken back. No program opens a browser: the page has the address."""
    return _SignIn(agent, PLANS[plan], voice, gone, page=True).run()


class _TooLong(Exception):
    """A program that was given a time has not ended within it."""


class _SignIn:
    """One sign-in, from what the agent is set to now to its first answer on the plan.

    Nothing of the agent's settings is changed before it is known that somebody is signed in. What
    is written then is taken back where the agent gets no answer on the plan."""

    def __init__(self, agent: Agent, plan: Plan, voice: Voice, gone: Callable[[], bool],
                 page: bool = False, again: str = ""):
        self.agent, self.plan, self.voice, self.gone, self.page = agent, plan, voice, gone, page
        self.again = again or _command(f"sign-in {plan.word}", agent.profile)
        command = hermes_command()
        if command is None:
            raise Stopped("no_hermes", NO_HERMES)
        self.command = command
        self.asked = self._hermes(_name(agent))
        self.program = ""           # Claude's program
        self.own = ""               # the agent's own directory for its sign-in
        self.added = False          # whether this run has had Hermes install the plugin
        self.made = False           # whether this run has signed somebody in
        self.typed = False          # whether a page has handed on a code
        self.until = 0.0            # when the program that runs now is ended
        self.written: list[tuple[str, object]] = []     # each setting, with what it was before

    def _hermes(self, name: str) -> _Hermes:
        """Hermes for an agent. Its answers are waited for only while the sign-in is wanted."""
        return _Hermes(self.command, name, gone=self.gone)

    def run(self) -> str:
        try:
            return self._run()
        except (KeyboardInterrupt, EOFError, _Gone):
            raise self._canceled() from None
        except HermesFailed as error:
            raise self._stopped("failed", f"{error}.") from None
        except OSError as error:        # a program that cannot be started, for one
            raise self._stopped("failed", f"{paths.refused(error) or error}.") from None
        except BaseException:
            self._take_back()
            raise

    def _run(self) -> str:
        name, kept, by = self.plan.name, "", ""
        if self.plan is CLAUDE:
            by = ", and Claude's own program does the sign-in"
        elif _name(self.agent) != "default":
            kept = (" The sign-in is kept with the default agent, where all agents of this "
                    "computer find it.")
        self.voice.say(
            f"Signing the Hermes agent at {self.agent.home} in to {name}.{kept} You approve this "
            f"on {PAGE_OF[self.plan.word]} own page{by}. JobOS sees no password and keeps no "
            "sign-in.")
        now = _now(self.asked)
        if now.provider not in ("", self.plan.provider) and not self.voice.choose("provider", (
                f"The agent is set to the provider {now.provider} now. Have it answer on your "
                f"{name} plan from now on?")):
            raise Stopped("left", LEFT)
        if self.plan is CLAUDE:
            self._has_claudes_program()
            self._has_the_plugin()
        held = self._holds()
        if held.state != "signed_in":
            said = self._program_signs_in()
            # The program says so. Hermes is asked as well, and this run can end before it answers.
            self.made = True
            held = self._holds()
            if held.state != "signed_in":
                self.made = False
                raise self._older(held) or self._failed(held.why or said)
        # What is said of the limit ends in a command, which has a line of its own.
        limit = f"{self._past_the_limit()}\n" if self.plan is CLAUDE else ""
        self.voice.say(f"{self._who(held)} {limit}The agent is asked one short question now, which "
                       "uses a little of the plan.")
        self.voice.checking()
        model = self._answers(now)
        profile = self.agent.profile
        return (f"The Hermes agent at {self.agent.home} answers on your {name} plan now, with the "
                f"model {model}. `{hermes.by_hand(profile, 'model')}` chooses another one. "
                f"`{_command('account', profile)}` says at any time what the agent runs on, and "
                f"`{_command('sign-out', profile)}` signs it out.{_steps_in(now)}")

    def _holds(self) -> _Held:
        """Whether somebody is signed in, by the word of Hermes. An account that is charged by use
        ends the sign-in: it would go before the plan."""
        held = _holds(self.asked, self.plan, limits=self.plan is not CLAUDE)
        if held.state == "by_use":
            raise self._by_use(held)
        return held

    def _by_use(self, held: _Held) -> Stopped:
        text, to_do, command = _charged(self.plan, held, self.agent)
        return self._stopped("by_use", text, f"{to_do} {command}", command)

    def _who(self, held: _Held) -> str:
        """That somebody is signed in, and at the command also who, where it is known."""
        who = f", as {held.who}" if held.who and not self.page else ""
        if not self.made:
            return (f"Claude's program on this computer is signed in already{who}."
                    if self.plan is CLAUDE else
                    f"Hermes is signed in to {self.plan.name} already.")
        plan = f", on the plan {held.plan}" if held.plan else ""
        without = f" {WITHOUT_PLAN[self.plan.word]}" if self.plan.word in WITHOUT_PLAN else ""
        return f"Signed in to {self.plan.name}{who.removeprefix(',')}{plan}.{without}"

    # What Claude needs

    def _has_claudes_program(self) -> None:
        """See to it that Claude's program is there and is not signed in with something that is
        charged by use. JobOS does not put the plan in the place of that: somebody's work with
        Claude Code can rest on it."""
        self.program = _claude() or ""
        if not self.program:
            raise _no_claude(self.again, self.gone)
        self.own = _own_directory(self.asked)
        if kind := _by_use(_claude_says(self.program, self.own, self.asked)):
            raise self._by_use(_Held("by_use", why=kind, own=self.own))

    def _has_the_plugin(self) -> None:
        """Have Hermes install the plugin for this agent where the person says yes.

        Its code runs inside the agent, and Hermes installs it without a question, so JobOS asks.
        Hermes looks through a plugin before it installs it. What it finds is passed on, and the
        installation is never forced. One that a person has switched off stays off."""
        status = self._plugin()
        if status == "disabled":
            command = hermes.by_hand(self.agent.profile, f"plugins enable {self.plan.provider}")
            text = "The plugin for Claude is switched off in this agent."
            raise Stopped("no_plugin", text, command, f"{text} This switches it on: {command}")
        if status:
            return
        if not self.voice.choose("plugin", (
                f"To answer on a Claude plan, Hermes needs a plugin: `{CLAUDE_PLUGIN}`, by the "
                "makers of Hermes, who call it experimental. Hermes downloads it from its own "
                "catalog. It runs inside the agent from then on, and it updates Claude's program "
                "by itself. Hermes asks nothing more before it installs it. Install it?")):
            raise Stopped("no_plugin", f"{WITHOUT_PLUGIN} {UNCHANGED}")
        words = ["plugins", "install", CLAUDE_PLUGIN]
        self.added = True
        try:
            status, said = self._watched(self.asked.command + words, INSTALL_SECONDS)
        except _TooLong:
            status, said = 1, f"it did not end within {_span(INSTALL_SECONDS)}"
        if status != 0 or not self._plugin():
            command = hermes.by_hand(self.agent.profile, " ".join(words))
            text = f"Hermes did not install the plugin: {said}."
            raise Stopped("no_plugin", text, command,
                          f"{text} To see all it says, and to answer what it asks: {command}")
        self.voice.say(f"The plugin is installed in the agent at {self.agent.home}.")

    def _plugin(self) -> str:
        """How the plugin for Claude stands in the agent, in Hermes's word, or nothing."""
        listed = _json(self.asked.ask("plugins", "list", "--user", "--json"))
        return next((str(each.get("status")) for each in listed or ()
                     if isinstance(each, dict) and each.get("name") == self.plan.provider), "")

    def _plugin_stays(self) -> bool:
        """Whether the plugin is there because of this run, which can have ended while Hermes
        installed it. Where Hermes does not say, it counts as there."""
        try:
            return self.added and bool(self._plugin())
        except (HermesFailed, KeyboardInterrupt):
            return True

    def _past_the_limit(self) -> str:
        """Have the agent stop at the limit of a Claude plan where nobody has said what it is to
        do there, and return what it does. The plugin by itself goes on, and the person pays."""
        key = f"{CLAUDE_SETTINGS}.extra_usage"
        value = self.asked.setting(key)
        if not value:
            self._write(key, "stop")
        by_hand = hermes.by_hand(self.agent.profile, f"plugins config {self.plan.provider}")
        reached = "When the plan's limit is reached, the agent"
        if does := PAST_THE_LIMIT.get(str(value)):
            return (f"{reached} {does}, because `extra_usage` is set to `{value}`. To have it stop "
                    f"there, set it to `stop` here:\n  {by_hand}")
        return (f"{reached} stops until it resets and does not go on at the price of extra usage. "
                f"To let it go on and pay, set `extra_usage` to `allow` here:\n  {by_hand}")

    # How it ends

    def _stopped(self, word: str, text: str, to_do: str = "", command: str = "",
                 same: str = "", besides: str = "") -> Stopped:
        """The end of a sign-in, after what was written is taken back. `to_do` is what the person
        can do, as the command says it."""
        same, left = same or (LEFT if self.made else UNCHANGED), self._take_back()
        if self._plugin_stays():
            same = ("The agent's settings are as they were. The plugin stays installed. While it "
                    "is there, Hermes's provider anthropic does not use the sign-in of Claude's "
                    "program. To take it out: "
                    f"`{hermes.by_hand(self.agent.profile, f'plugins remove {self.plan.provider}')}"
                    "`.")
        text = f"{text} {left or same}{besides}"
        return Stopped(word, text, command, f"{text} {to_do}".rstrip())

    def _canceled(self) -> Stopped:
        return self._stopped("canceled", CANCELED if not self.made else (
            f"You are signed in to {self.plan.name}, and the question to the agent was canceled."))

    def _failed(self, why: str) -> Stopped:
        """That the program ended without a sign-in. In a terminal its words stand there already."""
        return self._stopped("failed", f"The sign-in did not work{f': {why}' if why else ''}.",
                             f"To start anew: {self.again}", self.again)

    def _older(self, held: _Held) -> Stopped | None:
        """That the default agent is signed in and this one is not, where that is so. Hermes asks
        for the default agent's sign-in only where an agent has none, and one that has ended
        counts as well."""
        if self.plan is CLAUDE or _name(self.agent) == "default" or _holds(
                self._hermes("default"), self.plan, limits=False).state != "signed_in":
            return None
        command = _command(f"sign-out {self.plan.word}", self.agent.profile)
        return self._stopped("failed", (
            f"You are signed in to {self.plan.name} with the default agent, but this agent has an "
            f"older sign-in of its own, which goes before it: {held.why}."),
            f"To take the older one out: {command}, and then {self.again}", command, LEFT)

    # The program that signs in

    def _program_signs_in(self) -> str:
        """Have the program sign in, and return its last line where JobOS has read it.

        For ChatGPT and for Grok JobOS has Hermes keep one sign-in, with the default agent,
        whichever agent answers on it. An agent that has none of its own uses that one. Hermes
        warns of a second sign-in of one OpenAI account, because OpenAI then ends the older one.
        Of xAI it says nothing like it."""
        if self.plan is CLAUDE:
            command = [self.program, *CLAUDE_SIGNS_IN.split()]
            env = _claude_environment(self.own)
        else:
            command = [*self._hermes("default").command, "auth", "add",
                       self.plan.provider, *(["--no-browser"] if self.page else [])]
            env = _environment()
        if self.page:
            env["BROWSER"] = "true"         # a program that does nothing
        self.until = time.monotonic() + SIGN_IN_SECONDS
        try:
            if self.voice.terminal:
                status, said = self._in_the_terminal(command, env), ""
            elif WINDOWS and self.plan is not CLAUDE:
                raise Stopped("not_here", (
                    "This sign-in shows a code while it waits, and on Windows JobOS runs it in a "
                    "terminal window alone. Have the person run this in one:"), self.again)
            else:
                status, said = self._through_jobos(command, env)
        except _TooLong:
            if self.typed:
                raise self._failed("Claude's program did not check the code within "
                                   f"{_span(CODE_SECONDS)}") from None
            raise self._stopped("too_late", "The sign-in was not approved in time and has ended.",
                                f"To start anew: {self.again}", self.again) from None
        if status in (130, -signal.SIGINT):         # Ctrl-C, which the program took for itself
            raise _Gone
        if status != 0:
            raise self._failed(said)
        return said

    def _in_the_terminal(self, command: list[str], env: dict[str, str]) -> int:
        """Run the program with the terminal of this command, and return its status. What it shows
        and what is typed is between it and the person.

        Ctrl-C reaches it as well, and Claude's program has its own last word then. Hermes can
        answer it with a page of Python's errors, so it is started to ignore it, and JobOS ends
        it. Such a start is one of Linux and macOS: on Windows Hermes hears Ctrl-C too. It is safe
        only where JobOS runs no second thread, and none runs here: `_side_by_side` waits for the
        end of its threads, and `talk.Program`, which has one, is not used before Hermes has
        signed in."""
        hears = WINDOWS or self.plan is CLAUDE
        child = subprocess.Popen(command, env=env, preexec_fn=None if hears else _ignore_ctrl_c,
                                 **programs.of_the_person())
        try:
            while True:
                try:
                    return child.wait(HALF)
                except subprocess.TimeoutExpired:
                    self._go_on()
        except KeyboardInterrupt:
            if hears:
                with contextlib.suppress(subprocess.TimeoutExpired):
                    child.wait(talk.GRACE)
            raise
        finally:
            talk.end_gently(child)

    def _through_jobos(self, command: list[str], env: dict[str, str]) -> tuple[int, str]:
        """Run the program, pass on what it prints, and return its status and its last line.

        The address and the code are shown in one sentence. Until both are there, a line waits for
        a moment, and then it is passed on as it came: where a program words them anew, the person
        still reads them.

        Hermes gets a pseudo-terminal, to which every program writes each line at once, and it
        reads nothing. Hermes 1.1.1 does so at a pipe as well, but only because of the way in which
        it sets up its logging. Claude's program gets a pipe, and it reads the code that its page
        shows. A page hands it that code. What is typed into the command goes to it directly, and
        JobOS does not have it."""
        claude, reads = self.plan is CLAUDE, subprocess.DEVNULL
        if claude:
            reads = subprocess.PIPE if self.page or _brings_nothing(0) else 0
        if not self.page:
            self.voice.say("Show the person the next lines at once, and leave this command "
                           "running. It ends by itself, after twenty minutes at the latest.")
        ends = time.time() + self.until - time.monotonic()
        lines, waiting, placed, last = [], [], False, time.monotonic()
        with talk.Program(command, env, not claude, reads) as program:
            def typed(code: str) -> None:
                self.voice.checking()
                self.typed, self.until = True, time.monotonic() + CODE_SECONDS
                program.type(code)

            for line in self._lines(program):
                if line is not None:
                    lines.append(line)
                    waiting.append(line)
                    last = time.monotonic()
                if not placed and (found := self._place("\n".join(lines))):
                    placed, waiting = True, []
                    self.voice.place(*found, ends, typed if claude else None)
                if waiting and (placed or time.monotonic() - last >= QUIET):
                    waiting = self._pass_on(waiting)
            self._pass_on(waiting)
            return program.status(), _line("\n".join(lines))

    def _pass_on(self, lines: list[str]) -> list[str]:
        for line in lines:
            self.voice.say(_shown(line))
        return []

    def _place(self, said: str) -> tuple[str, str | None] | None:
        """The address at which the person signs in and the code for it, once both were printed.
        Claude has no code to enter there. An address on a host that is not the provider's is not
        named as that place."""
        for address in _ADDRESS.findall(said):
            address = address.rstrip(".,;:)")
            host = urllib.parse.urlsplit(address).hostname or ""
            if any(host == own or host.endswith(f".{own}") for own in self.plan.hosts):
                if self.plan is CLAUDE:
                    return address, None
                code = _CODE.search(said)
                return (address, code[1]) if code else None
        return None

    def _watched(self, command: list[str], seconds: float) -> tuple[int, str]:
        """Run a program that asks nothing and can take a while, and return its status and its
        last line."""
        self.until = time.monotonic() + seconds
        with talk.Program(command, _environment(), False, subprocess.DEVNULL) as program:
            lines = [line for line in self._lines(program) if line]
            return program.status(), _line("\n".join(lines))

    def _lines(self, program: talk.Program) -> Iterator[str | None]:
        """What a program prints until it has ended: each line as it comes, and None after each
        half second without one. In between it is looked whether the program is to be ended."""
        while True:
            ended = program.status() is not None
            line = program.line(HALF)
            if line is None and ended:
                return
            yield line
            self._go_on()

    def _go_on(self) -> None:
        if self.gone():
            raise _Gone
        if time.monotonic() >= self.until:
            raise _TooLong

    # The settings and the question

    def _answers(self, now: _Now) -> str:
        """Have the agent answer on the plan, and return the model that did.

        Where another provider was set, the question comes before the settings: Hermes drops the
        address of a provider when it is replaced, and nothing brings it back. Where none was set,
        nothing is lost, and Hermes answers no question before one is there.

        A model that was set for this plan stays. One that was set for another is replaced by the
        one with which the plan begins. Where none is set, Hermes has a first choice, but for
        Claude. A daily pass needs a model that is set."""
        own = now.provider == self.plan.provider
        chosen = own and now.model
        model = "" if chosen or not now.model and self.plan is not CLAUDE \
            else self.plan.begins_with
        if now.provider and not own:
            answered = self._ask_agent(model, self.plan.provider)
            self._write("model.default", model or answered)
            self._write("model.provider", self.plan.provider)
            return answered
        if not own:
            self._write("model.provider", self.plan.provider)
        answered = self._ask_agent(model)
        if not chosen:
            self._write("model.default", model or answered)
        return answered

    def _write(self, key: str, value: str) -> None:
        # Noted first: a call that is ended half-way can have written it.
        self.written.append((key, self.asked.setting(key)))
        self.asked.ask("config", "set", key, value)

    def _take_back(self) -> str:
        """Give each setting that this run has written what it was before. Returns a sentence on
        one with which that did not work."""
        self.asked.gone = _never        # nobody waits any more, and they go back all the same
        left = ""
        while self.written:
            key, before = self.written[-1]
            try:
                if before in (None, ""):
                    self.asked.take_away("config", "unset", key, none=hermes.NOT_SET)
                else:
                    self.asked.ask("config", "set", key, str(before))
            except KeyboardInterrupt:       # the sign-in ends already, but not without this
                continue
            except HermesFailed as error:
                left = f"The agent's setting `{key}` could not be taken back: {_why(error)}."
            self.written.pop()
        return left

    def _ask_agent(self, model: str, provider: str = "") -> str:
        """Ask the agent one question on the plan and return the model that answered. Hermes writes
        into a file who did: another provider can have stepped in."""
        with tempfile.TemporaryDirectory(prefix="jobos-", ignore_cleanup_errors=True) as directory:
            file = Path(directory, "usage.json")
            words = ["-z", ASKED, "-t", "todo", "--usage-file", str(file)]
            words += ["--provider", provider] if provider else []
            words += ["-m", model] if model else []
            try:
                status, said = self._watched(self.asked.command + words, TRIAL_SECONDS)
            except _TooLong:
                raise self._no_answer(
                    f"it did not answer within {_span(TRIAL_SECONDS)}") from None
            told = files.read_json(file)
        told = told if isinstance(told, dict) else {}
        by, answered = told.get("provider"), told.get("model")
        if status != 0 or told.get("completed") is False:
            # The last line that Hermes prints can be that the question may be sent again.
            raise self._no_answer(_line(str(told["failure"])) if told.get("failure") else said)
        if told.get("completed") is not True or not by or not answered:
            raise self._no_answer("Hermes did not say who answered")
        if by != self.plan.provider:
            raise self._stopped("other_answered", (
                f"You are signed in to {self.plan.name}, but the provider {by} answered in its "
                "place."), same=LEFT)
        return str(answered)

    def _no_answer(self, why: str) -> Stopped:
        """That the agent got no answer on the plan. A sign-in that was there before can be the
        reason, so it is said how a new one is made."""
        to_do = command = besides = ""
        if self.plan.word == "grok" and "403" in why:
            besides = (" xAI refuses some plans here although the sign-in works. An API key of xAI "
                       "does work. It is charged by use, and "
                       f"`{hermes.by_hand(self.agent.profile, 'model')}` sets it up.")
        elif not self.made:
            besides = " This sign-in was there before."
            if self.plan is CLAUDE:
                command = _claude_by_hand(self.own, CLAUDE_SIGNS_IN)
                to_do = f"To sign Claude's program in anew: {command}"
            else:
                command = _command(f"sign-out {self.plan.word}", None)
                to_do = f"To make a new one: {command}, and then {self.again}"
        return self._stopped("no_answer", (
            f"You are signed in to {self.plan.name}, but the agent got no answer on it: {why}."),
            to_do, command, LEFT, besides)


def _ignore_ctrl_c() -> None:
    """What a program does before it begins that is to ignore Ctrl-C, with all that it starts."""
    signal.signal(signal.SIGINT, signal.SIG_IGN)


def _span(seconds: float) -> str:
    return f"{seconds // 60} minutes" if seconds >= 120 else f"{seconds} seconds"


def _brings_nothing(number: int) -> bool:
    """Whether an open file that is to be a program's input has nothing for it and never will: the
    one that is always empty, or a pipe whose other end is closed. Claude's program gives up a
    sign-in at the end of its input, also one that the browser on this computer could still finish.
    """
    try:
        kind = os.fstat(number).st_mode
        if stat.S_ISREG(kind):
            return False
        if WINDOWS:
            import ctypes
            import msvcrt
            system = ctypes.windll.kernel32
            handle, found = ctypes.c_void_p(msvcrt.get_osfhandle(number)), ctypes.c_ulong()
            if stat.S_ISCHR(kind):      # the empty device counts as a terminal, but has no mode
                return not system.GetConsoleMode(handle, ctypes.byref(found))
            # A pipe is looked into in vain once it is empty and its other end is closed.
            return not system.PeekNamedPipe(handle, None, 0, None, ctypes.byref(found), None)
        if stat.S_ISCHR(kind):
            return not os.isatty(number)
        if not select.select([number], [], [], 0)[0]:
            return False
        import fcntl
        import termios
        there = fcntl.ioctl(number, termios.FIONREAD, bytes(4))     # how many bytes, as a number
        return not any(there)       # it has ended: it can be read, and nothing is there
    except OSError:
        return True


class _Person(Voice):
    """The voice of the command: a person at a terminal, or whoever reads what it prints."""

    def __init__(self, screen: setup.Terminal, terminal: bool, plan: Plan, yes: bool):
        self.screen, self.terminal, self.plan, self.yes = screen, terminal, plan, yes

    def say(self, text: str) -> None:
        self.screen.say(text)

    def choose(self, asks: str, question: str) -> bool:
        if self.yes or self.terminal:
            return self.yes or self.screen.choose(question, ["Yes.", "No."], 1) == 0
        if asks == "plugin":
            raise Stopped("no_plugin", f"{WITHOUT_PLUGIN} {UNCHANGED} --yes installs it without a "
                                       "question.")
        now = question.partition(" Have it ")[0]
        raise Stopped("left", f"{now} --yes has it answer on your {self.plan.name} plan in its "
                              "place.")

    def place(self, address: str, code: str | None, until: float,
              typed: Callable[[str], None] | None) -> None:
        self.say(f"Open {address} and enter the code {code} there." if code else
                 f"Open {address} and sign in there. If Claude then shows a code, type it into "
                 "this command as one line.")


@contextlib.contextmanager
def _told_to_end() -> Iterator[None]:
    """Have each request to end this command raise `KeyboardInterrupt`, as Ctrl-C does, so that
    the program under it is ended and what was written is taken back. A second request changes
    nothing about that. A signal that this command was started to ignore stays ignored."""
    numbers = [getattr(signal, name) for name in ("SIGINT", "SIGTERM", "SIGHUP")
               if hasattr(signal, name)]
    before = {number: signal.getsignal(number) for number in numbers}
    heeded = [number for number in numbers if before[number] is not signal.SIG_IGN]

    def ended(*_) -> None:
        for number in heeded:
            signal.signal(number, signal.SIG_IGN)
        raise KeyboardInterrupt

    for number in heeded:
        signal.signal(number, ended)
    try:
        yield
    finally:
        for number in heeded:
            signal.signal(number, before[number])


def _sign_in(args: argparse.Namespace) -> int:
    command = hermes_command()
    if command is None:
        return _no_hermes()
    screen = setup.Terminal()
    terminal = screen.interactive() and sys.stdout.isatty()
    if args.plan is None and not terminal:
        print("jobos: Name the plan: jobos hermes sign-in chatgpt, claude or grok.",
              file=sys.stderr)
        return 2
    profile = args.profile or None
    with _told_to_end():
        try:
            plan = PLANS[args.plan or _which(screen, profile)]
            again = _command(f"sign-in {plan.word}", profile) + (" --yes" if args.yes else "")
            agent = _agent(command, profile)
            screen.say(_SignIn(agent, plan, _Person(screen, terminal, plan, args.yes),
                               _never, again=again).run())
        except HermesFailed as error:
            print(f"jobos: {error}", file=sys.stderr)
        except Stopped as error:
            return _ended(error, terminal)
        except (KeyboardInterrupt, EOFError):
            return _ended(Stopped("canceled", f"{CANCELED} {UNCHANGED}"), terminal)
        else:
            return 0
    return 1


def _ended(error: Stopped, terminal: bool) -> int:
    if error.word == "canceled" and terminal:
        print()         # behind the ^C that the terminal shows
    print(f"jobos: {error}", file=sys.stderr)
    return 130 if error.word == "canceled" else 1


def _which(screen: setup.Terminal, profile: str | None) -> str:
    """The plan that the person pays for."""
    screen.say(f"An API key is not a plan: `{hermes.by_hand(profile, 'model')}` sets one up, and "
               "it is charged by use.")
    words = list(PLANS)
    return words[screen.choose("Which plan do you pay for? The agent answers on it from then on.",
                               [PAID_AS[word] for word in words])]


# Signing out


def sign_out(agent: Agent, plan: str | None) -> str:
    """Sign an agent out of a plan, or out of the one that it is set to where `plan` is None, and
    return the sentences that say what holds now.

    Claude's own program stays signed in: Claude Code uses the same sign-in, and so can every
    agent of this computer. Raises `Stopped` where there is no `hermes`, and `HermesFailed` where
    Hermes does not sign out."""
    command = hermes_command()
    if command is None:
        raise Stopped("no_hermes", NO_HERMES)
    asked = _Hermes(command, _name(agent))
    left = PLANS[plan] if plan else _plan_of(_now(asked))
    who = f"The Hermes agent at {agent.home}"
    if left is None:
        # A sign-in that got no answer takes the settings back and leaves the account signed in.
        return (f"{who} is set to none of the three plans. A sign-in to one of them can be there "
                "all the same. To end it, name the plan: chatgpt, claude or grok. For ChatGPT:\n"
                f"{_command('sign-out chatgpt', agent.profile)}")
    # Asked before it ends: Hermes says that it signed out also where it only changed the setting.
    signed_in = (left is not CLAUDE
                 and _holds_or_why(asked, left, limits=False).state == "signed_in")
    # Agents that have no sign-in of their own use the one of the default agent.
    default = _name(agent) == "default"
    shared = (default and signed_in
              and any(not hermes._same(each.home, agent.home) for each in _known()))
    _log_out(asked, left)
    now = _now(asked)
    if now.provider == left.provider:
        # Hermes leaves the setting where it has another name of the provider, and where it does
        # not know the provider, because its plugin was taken out.
        asked.ask("config", "set", "model.provider", "auto")
        now = now._replace(provider="")
    said = (f"{who} does not use your {left.name} plan any more" if left is CLAUDE
            else f"{who} is signed out of {left.name}")
    again = ""
    if now.provider:
        said += f". It is set to the provider {now.provider}, as before."
    else:
        said += (" and has no account set now. Where Hermes finds an API key of yours, it answers "
                 "with that, and that is charged by use.")
        again = (f" To sign it in{' again' if signed_in else ''}: "
                 f"{_command('sign-in', agent.profile)}")
    if left is CLAUDE:
        return said + _claude_stays(asked)
    if shared:
        said += (" Agents without a sign-in of their own used this one, and they are signed out "
                 "with it.")
    elif not default and _holds_or_why(asked, left, limits=False).state == "signed_in":
        said += (" The sign-in of the default agent stays, and Hermes may fall back on it. To end "
                 f"that one as well: {_command(f'sign-out {left.word}', None)}")
        again = again.replace(" ", "\n", 1)         # each command ends its line
    return said + again


def _log_out(asked: _Hermes, plan: Plan) -> None:
    """Have Hermes forget the sign-in of the agent. It has none for a provider that it does not
    know, because its plugin was taken out."""
    try:
        asked.ask("auth", "logout", plan.provider)
    except HermesFailed as error:
        if "Unknown provider" not in error.output:
            raise


def _claude_stays(asked: _Hermes) -> str:
    """That Claude's own program stays signed in, where it is, with a blank before it."""
    program = _claude()
    own = _own_directory(asked) if program else ""
    if not program or _claude_says(program, own, asked).get("loggedIn") is not True:
        return ""
    by_hand = _claude_by_hand(own, "auth logout")
    if own:
        return f" Claude's own program stays signed in on this computer. This ends it: `{by_hand}`"
    return (" Claude's own program stays signed in on this computer, because Claude Code and other "
            f"agents use the same sign-in. This ends it for all of them: `{by_hand}`")


def _sign_out(args: argparse.Namespace) -> int:
    command = hermes_command()
    if command is None:
        return _no_hermes()
    try:
        agent = _agent(command, args.profile or None)
        setup.Terminal().say(sign_out(agent, args.plan))
    except HermesFailed as error:
        print(f"jobos: {error}", file=sys.stderr)
        return 1
    return 0
