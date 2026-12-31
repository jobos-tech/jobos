"""What of an agent's calls reaches somebody else or another computer, and that none of it is let
through in a turn of the autopilot in which no yes of the person holds.

The text of a turn tells the agent to send nothing without that yes (`jobos.server.autopilot`), and
a model follows words most of the time. This is a second line behind the words. Hermes asks the
plugin before each call of a tool, and the plugin refuses what `reaches` names, unless the server
says that a yes holds. It is no wall: a program that the agent writes itself can still send, and so
can a page that it operates.

Such a chat is told by the text with which JobOS begins each turn. In every other chat nothing is
looked at and nothing is refused, and neither is it once the person writes into such a chat
themselves.
"""

from __future__ import annotations

import itertools
import json
import re
import shlex
import sys
from typing import Any, Callable
from urllib.parse import urlsplit

from .tools import Server

BEGINS = ("JobOS hands you a task ", "JobOS brings you the person's answer ",
          "JobOS has stored nothing for turn ",
          "You wanted to look at this again, and it is time now. ")
"""How the text of a turn begins, whichever way the turn came about (`Autopilot.text`, `again`)."""

_TURN = re.compile(r"`turn` (\d+)")

KEPT = "_jobos_outward"
"""Where the chats stand in `sys`: Hermes loads a plugin again in a process that runs on, and the
turn that is running then is still one."""

SECONDS = 5.0
"""How long the server has to say whether a yes holds. Hermes gives a hook 30 seconds, and refuses
the call after that."""

REFUSED = ("JobOS did not let this through: {what} reaches somebody else or speaks for the person, "
           "and {why}. Take no other way to the same end. Where the step is needed, end the turn: "
           "call `jobos_outcome` with `turn` {turn}, `outcome` `needs` and your `question`, and "
           "name in `step` this one step and whom it reaches.")
NO_YES = "no yes of the person holds in this turn"
NOT_TOLD = "JobOS could not find out whether the person has said yes to it"

# By the name of a tool

OWN = frozenset(("discord", "discord_admin", "message_agent"))
"""The tools of Hermes itself that reach somebody, as Hermes Agent 1.1.2 has them."""

STARTS_LATER = frozenset(("create", "update", "resume", "run"))
"""What `cronjob_manage` can do after which something runs in a chat that belongs to no turn."""

SENDS = frozenset("announce broadcast forward invite notify publish send share tweet".split())
SEEN = frozenset("comment comments event events invitation invitations issue meeting meetings "
                 "member members message messages permission permissions post pull reaction reply "
                 "respond review".split())
READS = frozenset("count describe download fetch find get list query read search show view".split())
"""Words in the name of a tool. One of `SENDS` says that it reaches somebody. One of `SEEN` says so
too, unless one of `READS` stands beside it: `create_event` does, and `list_events` does not."""

_WORD = re.compile(r"[A-Z]+(?![a-z])|[A-Z]?[a-z]+")

# By a command

SENDERS = frozenset(("mail", "mailx", "msmtp", "mutt", "neomutt", "s-nail", "sendmail", "ssmtp",
                     "swaks", "xurl", "scp", "sftp", "ssh", "hermes", "hermes_cli", "jobos"))
"""Programs that reach somebody or another computer however they are called. `hermes`, whose module
is `hermes_cli`, sends to messengers and begins chats that belong to no turn, and with `jobos` an
agent could say yes in the person's place."""

BY_WORD = frozenset(("gws", "himalaya"))
"""Programs that do where the words behind them say so, as the name of a tool does."""

PUBLISHES = {"git": "push", "npm": "publish", "docker": "push", "twine": "upload"}
"""Programs that publish with one of their words."""

ELSEWHERE = frozenset("aws az gcloud gh glab helm kubectl terraform".split())
READING = frozenset("checks clone describe diff download get help list log logs ls plan search "
                    "show status version view".split())
"""Programs that act on a code host, a cloud or a cluster, unless one of their first words is one
that only reads."""

STARTS = {"sudo": "ughpCrtTUDR", "doas": "uC", "env": "uC", "nohup": "", "setsid": "", "exec": "a",
          "command": "", "nice": "n", "ionice": "cnp", "timeout": "ks", "time": "fo",
          "stdbuf": "ioe", "xargs": "InPLdEsa"}
"""Programs that start the one that is named behind them, each with those of its options that take
the next word."""

SHELLS = frozenset(("sh", "bash", "dash", "zsh", "ksh"))
KEYWORDS = frozenset(("if", "then", "elif", "else", "while", "until", "do", "!", "{"))

CURL_VALUES = "AbcCDeEHmoPQrtuUwxyYz"
"""The options of curl with one letter that take a value and send nothing."""

_PYTHON = re.compile(r"(?:python[\d.]*w?|py)$")
_MODULE = re.compile(r"-[^-WX]*?m(.*)$", re.DOTALL)
_ASSIGNED = re.compile(r"\w+=")
_PLAIN = re.compile(r"\+?[a-z][a-z-]*$")
_ADDRESS = re.compile(r"[a-z][a-z0-9+.-]*://", re.IGNORECASE)
_HERE = re.compile(r"(?:localhost|127(?:\.\d+){3}|\[::1\])(?:[:/]|$)")
_BODY = re.compile(r"^([^\n]*)<<-?[ \t]*(['\"]?)(\w+)\2([^\n]*)\n(.*?)^[ \t]*\3[ \t]*$",
                   re.MULTILINE | re.DOTALL)
_ENDS = set(";&|()\n")


def turn_of(message: Any) -> int | None:
    """The number of the turn that JobOS begins with a message, or None for any other message. The
    last one that the text names is its own: a quotation in it can name another."""
    if not isinstance(message, str) or not message.startswith(BEGINS):
        return None
    numbers = _TURN.findall(message)
    return int(numbers[-1]) if numbers else None


def _nowhere() -> int:
    """The port of a server that is not there."""
    return 0


def reaches(name: str, args: dict, own: Callable[[], int] = _nowhere) -> str:
    """What in a call of a tool reaches somebody else: the name of the tool or of the program, or
    nothing. `own` gives the port of JobOS's server. It is asked where a command sends something to
    this computer, and what it raises comes through."""
    if name == "tool_call":     # by which Hermes has tools called that it does not list
        return next(filter(None, (reaches(str(one.get("name")), one.get("arguments") or {}, own)
                                  for one in args.get("calls") or [])), "")
    if name == "terminal":
        return sends(str(args.get("command") or ""), own)
    if name == "process_manage":        # which types into a program that runs
        return sends(str(args.get("data") or ""), own)
    if name == "cronjob_manage":
        return name if args.get("action") in STARTS_LATER else ""
    return name if name in OWN or not name.startswith("jobos_") and _says_so(name) else ""


def _says_so(name: str) -> bool:
    """Whether the name of a tool says that it reaches somebody. In `mcp__SERVER__TOOL` the last
    part says it, and the name of the server does not count."""
    words = {word.lower() for word in _WORD.findall(name.rpartition("__")[2])}
    return not SENDS.isdisjoint(words) or READS.isdisjoint(words) and not SEEN.isdisjoint(words)


def sends(text: str, own: Callable[[], int] = _nowhere) -> str:
    """The program in a command line that reaches somebody else, or nothing. It is found behind
    `sudo`, `env` and the like, behind a pipe, in a substitution and in what a shell is given to
    run."""
    for words in _commands(text):
        for word in words:
            inner = [word.partition("$(")[2], *word.split("`")[1::2]]
            if found := next(filter(None, (sends(one, own) for one in inner if one)), ""):
                return found
        if found := _sender(words, own):
            return found
    return ""


def _commands(text: str) -> list[list[str]]:
    """The commands of a line for a shell, each as its words without their quotes. What is handed to
    a program as its input is none of them, unless that program is a shell."""
    def body(found: re.Match) -> str:
        runs = not SHELLS.isdisjoint(re.findall(r"\w+", found[1]))
        return f"{found[1]}{found[4]}\n{found[5] if runs else ''}"
    text = _BODY.sub(body, text.replace("\\\n", " "))
    lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()<>\n")
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r", True, ""
    try:
        tokens = list(lexer)
    except ValueError:      # a quote that nothing closes: a shell would wait, and this looks closer
        return _commands(re.sub(r"['\"\\]", " ", text))
    commands: list[list[str]] = [[]]
    names_a_file = False
    for token in tokens:
        if token and set(token) <= _ENDS | {"<", ">"}:
            names_a_file = "<" in token or ">" in token
            if not names_a_file:
                commands.append([])
        elif names_a_file:
            names_a_file = False
        else:
            commands[-1].append(token)
    return commands


def _sender(words: list[str], own: Callable[[], int]) -> str:
    """The program that reaches somebody else in the words of one command, or nothing."""
    words = [word.strip("`") for word in words]
    while words:
        first, words = words[0], words[1:]
        if first in KEYWORDS or _ASSIGNED.match(first):
            continue
        name = first.rpartition("/")[2].removesuffix(".exe")
        if name in SHELLS or name == "eval":
            return sends(" ".join(words) if name == "eval" else _script(words), own)
        if _PYTHON.match(name):
            words = _module(words)
            continue
        if name in STARTS:
            if name == "command" and words[:1] in (["-v"], ["-V"]):     # which asks where one is
                return ""
            words = _behind(STARTS[name], words)[name == "timeout":]
            continue
        if name == "find":
            return next(filter(None, (_sender(words[at + 1:], own)
                                      for at, word in enumerate(words)
                                      if word in ("-exec", "-execdir", "-ok", "-okdir"))), "")
        said = " ".join(filter(_PLAIN.match, words))
        gone = (name in SENDERS or name in BY_WORD and _says_so(said)
                or name in PUBLISHES and _publishes(name, words)
                or name in ELSEWHERE and not _only_reads(name, words)
                or name == "rsync" and any(map(_names_a_host, words))
                or name in ("curl", "wget") and _uploads(name, words) and _elsewhere(words, own))
        return name if gone else ""
    return ""


def _script(words: list[str]) -> str:
    """What a shell is given to run with `-c`, or nothing for one that runs a file."""
    for at, word in enumerate(words):
        if not word.startswith("-"):
            return ""
        if not word.startswith("--") and "c" in word:
            return " ".join(words[at + 1:at + 2])
    return ""


def _module(words: list[str]) -> list[str]:
    """The module that a Python runs with `-m`, as the name of a program, and the words behind it.
    Nothing for one that runs a file or a text."""
    at = 0
    while at < len(words) and words[at].startswith("-"):
        if found := _MODULE.match(words[at]):
            name, *behind = [*filter(None, found.groups()), *words[at + 1:], ""]
            return [name.partition(".")[0], *behind]
        at += 2 if words[at] in ("-W", "-X") else 1
    return []


def _behind(letters: str, words: list[str]) -> list[str]:
    """The words behind the options of a program. An option that ends with one of `letters` takes
    the next word."""
    at = 0
    while at < len(words) and words[at].startswith("-"):
        at += 2 if not words[at].startswith("--") and words[at][-1] in letters else 1
    return words[at:]


def _publishes(name: str, words: list[str]) -> bool:
    """Whether a program of `PUBLISHES` does. For git its first word says so: `git stash push` stays
    on this computer."""
    return PUBLISHES[name] in (_behind("Cc", words)[:1] if name == "git" else words)


def _only_reads(name: str, words: list[str]) -> bool:
    """Whether a call of a program of `ELSEWHERE` only reads. That is said by one of its first three
    words, up to an option behind them. An option before them is taken to have a value, which can be
    any word: `kubectl -n logs delete`. The first word of `aws` is a service, and one is `logs`."""
    if words[-1:] in (["--help"], ["--version"]):
        return True
    at = 0
    while at < len(words) and words[at].startswith("-"):
        at += 1 if "=" in words[at] else 2
    first = list(itertools.takewhile(lambda word: not word.startswith("-"), words[at:at + 3]))
    if name == "aws":
        first = first[1:] or first
    return any(word in READING or word.startswith(("describe-", "get-", "list-"))
               for word in first)


def _names_a_host(word: str) -> bool:
    """Whether one side of rsync is on another computer: `shop:returns/`, and not `./12:30/`."""
    return ":" in word.partition("/")[0] and not word.startswith("-") and not _HERE.match(word)


def _uploads(name: str, words: list[str]) -> bool:
    """Whether a call of curl or wget sends a body or a file, or asks for a change."""
    for at, word in enumerate(words):
        following = "".join(words[at + 1:at + 2])
        method = ""
        if word.startswith("--"):
            option, _, value = word.partition("=")
            if option.startswith(("--data", "--json", "--form", "--upload", "--mail", "--config",
                                  "--post", "--body")):
                return True
            method = value or following if option in ("--request", "--method") else ""
        elif name == "curl" and word.startswith("-"):
            for number, letter in enumerate(word[1:], 2):
                if letter in "dFTK":
                    return True
                if letter == "X":
                    method = word[number:] or following
                if letter == "X" or letter in CURL_VALUES:
                    break
        if method and method.upper() not in ("GET", "HEAD", "OPTIONS"):
            return True
    return False


def _elsewhere(words: list[str], own: Callable[[], int]) -> bool:
    """Whether the words name another computer than this one, the server of JobOS on this one, or
    no address that can be read. With the owner token, which lies in a file, a body for that server
    could say yes in the person's place."""
    def here(word: str) -> bool:
        try:
            url = urlsplit(word if _ADDRESS.match(word) else f"//{word}")
            port = url.port or (443 if url.scheme == "https" else 80)
        except ValueError:
            return False
        host = f"[{url.hostname}]" if url.hostname == "::1" else url.hostname or ""
        return bool(_HERE.match(host)) and port != own()
    named = [word for word in words if _ADDRESS.match(word) or _HERE.match(word)]
    return not named or not all(map(here, named))


def register(ctx, settings) -> None:
    """Have Hermes ask before each call of a tool. `settings` gives the plugin's settings, read anew
    at each call.

    A helper that the agent sends off has a chat of its own, and what holds for its sender holds for
    it. Hermes goes on with a call where a hook raises. So the one that refuses raises nothing, and
    refuses where it cannot find out."""
    kept = vars(sys).setdefault(KEPT, {"turns": {}, "helpers": {}})
    turns, helpers = kept["turns"], kept["helpers"]

    def begins(**given) -> None:
        chat, turn = given.get("session_id"), turn_of(given.get("user_message"))
        if turn:
            turns[chat] = turn
        else:
            turns.pop(chat, None)       # the person writes there, or another program of theirs

    def sent_off(**given) -> None:
        sender = given.get("parent_session_id")
        if turn := helpers.get(sender) or turns.get(sender):
            helpers[given.get("child_session_id")] = turn

    def back(**given) -> None:
        helpers.pop(given.get("child_session_id"), None)

    def asked(**given) -> dict | None:
        turn = helpers.get(given.get("session_id")) or turns.get(given.get("session_id"))
        if not turn:
            return None
        what, why = str(given.get("tool_name") or ""), NOT_TOLD
        try:
            what = reaches(what, given.get("args") or {}, lambda: Server(settings()).port)
            if not what or _holds(settings(), turn, what):
                return None
            why = NO_YES
        except Exception:       # closed, whatever it was
            pass
        return {"action": "block", "message": REFUSED.format(what=f"`{what}`", why=why, turn=turn)}

    for name, hook in (("pre_llm_call", begins), ("subagent_start", sent_off),
                       ("subagent_stop", back), ("pre_tool_call", asked)):
        ctx.register_hook(name, hook)


def _holds(settings: dict, turn: int, what: str) -> bool:
    """Whether a yes of the person holds in a turn, as the server says, which keeps what was
    refused."""
    answer = Server(settings).to_job("autopilot/reach", {"turn": turn, "what": what[:100]}, SECONDS)
    return json.loads(answer)["yes"] is True
