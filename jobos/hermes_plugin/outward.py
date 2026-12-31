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

import base64
import contextlib
import itertools
import json
import re
import shlex
import sys
from functools import partial
from typing import Any, Callable
from urllib.parse import urlsplit

from .powershell import ALIKE, UNREAD, Command, Text
from .tools import Server

BEGINS = ("JobOS hands you a task ", "JobOS brings you the person's answer ",
          "JobOS has stored nothing for turn ",
          "You wanted to look at this again, and it is time now. ")
"""How the text of a turn begins, whichever way the turn came about (`Autopilot.text`, `again`)."""

_TURN = re.compile(r"`turn` (\d+)")

_BY_HERMES = re.compile(r"\[(?:ASYNC DELEGATION|(?:IMPORTANT: )?(?:\d+ )?background process|"
                        r"IMPORTANT: (?:Watch patterns|Shell hook wake))", re.IGNORECASE)
"""How a message begins that Hermes Agent 1.1.2 itself writes into a chat, such as at the end of a
program that ran in the background. The agent goes on with it, and no person has said a word."""

KEPT = "_jobos_outward"
"""Where the chats stand in `sys`: Hermes loads a plugin again in a process that runs on, and the
turn that is running then is still one."""

SECONDS = 5.0
"""How long the server has to say whether a yes holds. Hermes gives a hook 30 seconds, and refuses
the call after that."""

A_MOMENT = 2.0
"""The same for whether the turn goes on, which is asked before every tool."""

NOTHING_MORE = "{why}, so do nothing more, call no other tool, and end your answer now."
STOPPED = "The person has stopped this turn"
ENDED = "This turn is over"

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
                     "swaks", "xurl", "scp", "sftp", "ssh", "hermes", "hermes_cli", "jobos",
                     "ftp", "plink", "pscp", "psftp", "winrs", "winscp", "xdg-email",
                     "send-mailmessage", "enter-pssession", "etsn", "new-pssession", "nsn",
                     "connect-pssession", "cnsn", "new-cimsession", "ncms"))
"""Programs that reach somebody or another computer however they are called. `hermes`, whose module
is `hermes_cli`, sends to messengers and begins chats that belong to no turn, and with `jobos` an
agent could say yes in the person's place. In the fourth line stand those that Windows has for ssh
and its like and the one of a Linux desktop that begins a letter, and then PowerShell's own, for a
letter and for a session on another computer, with their short names."""

BY_WORD = frozenset(("gws", "himalaya"))
"""Programs that do where the words behind them say so, as the name of a tool does."""

PUBLISHES = {"git": "push send-email", "npm": "publish", "docker": "push", "twine": "upload",
             "choco": "push", "dotnet": "push", "nuget": "push", "shortcuts": "run"}
"""Programs that publish with one of these words, git that mails a change among them, and the one
that runs a shortcut of the person on a Mac, which can do anything."""
OF_GIT = "Cc --config-env --git-dir --namespace --work-tree"
"""The options of git that take the next word, in the form of `STARTS`."""

COPIES = frozenset("copy copy-item cp cpi mi move move-item mv robocopy xcopy".split())
"""Programs that copy or move files, those of cmd and of PowerShell among them."""

_CODE_HOST = (
    "help|search|status|version|(?:gist|repo) clone|(?:alias|auth|cache|ci|config|extension|gist|"
    "issue|label|mr|org|pipeline|pr|project|release|repo|run|secret|snippet|variable|workflow) "
    "(?:checks|diff|download|list|ls|search|status|view)")
_NAMED = "(?:describe|get|list)-[a-z0-9-]+"
READING = {name: re.compile(f"(?:{words})(?: |$)") for name, words in {
    "aws": f"help|[a-z0-9-]+ (?:get|help|list|ls|tail|{_NAMED})",
    "az": f"(?:[a-z0-9-]+ )*(?:download|help|list|show|version|{_NAMED})$",
    "gcloud": "help|info|version|(?:(?:alpha|beta) )?[a-z0-9-]+ (?:[a-z0-9-]*s )*"
              f"(?:describe|get|list|ls|read|{_NAMED})",
    "gh": _CODE_HOST, "glab": _CODE_HOST,
    "helm": "get|help|history|list|ls|search|show|status|version",
    "kubectl": "api-resources|cluster-info|config view|describe|diff|events|explain|get|help|logs|"
               "rollout (?:history|status)|top|version",
    "terraform": "help|output|plan|show|version|(?:state|workspace) (?:list|show)"}.items()}
"""Programs that act on a code host, a cloud or a cluster, each with how its words begin where it
only reads. The verb of `aws` stands behind a service, that of `gh` and `glab` behind one of their
own groups, and that of `az` is the last word before the options. Before the verb of `gcloud` stand
a product and groups, whose names are plurals: with any other word there it is not known where the
verb is."""

VALUED = frozenset("-n --namespace --context --kubeconfig -R --repo --profile --region --output "
                   "--project --account".split())
ALONE = frozenset("--no-cli-pager --debug --quiet".split())
"""Options of these programs that can stand before the verb: those that take the next word, and
those that take none."""

WEB = frozenset(("invoke-restmethod", "irm", "invoke-webrequest", "iwr"))
"""PowerShell's commands that ask an address for something or give it something. Windows PowerShell
has `curl` and `wget` for the second one as well."""

THERE = {"invoke-command": "", "icm": "", "invoke-cimmethod": "-", "icim": "-",
         "invoke-wmimethod": "-"}
COMPUTER = ("cimsession", "cn", "computername", "connectionuri", "containerid", "cu", "hostname",
            "session", "sshconnection", "uri", "vmguid", "vmid", "vmname")
"""PowerShell's commands that run something, and their parameters with which that is on another
computer. The first one also takes it as its first word."""

OBJECTS = tuple((re.compile(rf"(?<![-\w$.])[\w.]*\b(?:{named})\b", re.IGNORECASE),
                 re.compile(rf"[.:](?:{sends})", re.IGNORECASE)) for named, sends in (
    (r"(?:excel|outlook|powerpoint|word)\.application|cdo\.message|msxml2\.\w*xmlhttp|"
     r"winhttprequest|smtpclient|smtpmail|httpclient",
     r"send(?:andreceive|forreview|mail)?(?:async)?\b"),
    (r"httpclient", r"(?:delete|patch|post|put)\w*async\b"),
    (r"webclient", r"(?:upload|openwrite)\w*"),
    (r"(?:ftp|http)?webrequest",
     r"\w*getrequeststream|method=(?!(?:get|head|options)\b)\S")))
"""The programs of Office and the classes of Windows and .NET that can send, each with the methods
by which they do. A program that only reads the person's calendar names none of these."""

OPENERS = frozenset(("explorer", "gio", "open", "saps", "start", "start-process", "xdg-open"))
STARTERS = frozenset(("start", "start-process", "saps"))
STARTED = ("args", "argumentlist", "filepath", "loaduserprofile", "lup", "nnw", "nonewwindow",
           "passthru", "path", "pspath", "usenewenvironment", "wait")
STARTED_WITH = ("credential", "environment", "redirectstandarderror", "redirectstandardinput",
                "redirectstandardoutput", "rse", "rsi", "rso", "runas", "verb", "windowstyle",
                "workingdirectory")
"""What opens a file or an address with the program that is there for it, and which of these also
start a program that is named behind them, in cmd and in PowerShell, with the parameters that stand
before that program or its words, and those that take a word of their own."""

STARTS = {
    "sudo": "ughpCrtTUDR --chdir --chroot --close-from --command-timeout --group --host "
            "--other-user --prompt --role --type --user",
    "doas": "uC", "env": "uCaP --argv0 --chdir --unset", "nohup": "", "setsid": "", "exec": "a",
    "command": "", "call": "", "nice": "n --adjustment", "ionice": "cnp --class --classdata",
    "timeout": "ks --kill-after --signal", "time": "fo --format --output",
    "stdbuf": "ioe --error --input --output",
    "xargs": "InPLdEsaJR --arg-file --delimiter --max-args --max-chars --max-procs "
             "--process-slot-var",
    "runuser": "ugGsw --group --shell --supp-group --user --whitelist-environment",
    "caffeinate": "tw", "wsl": "du --cd --distribution --shell-type --user"}
"""Programs that start the one that is named behind them, each with those of its options that take
the next word: their letters, and then the long ones."""

SHELLS = frozenset(("sh", "bash", "dash", "zsh", "ksh"))
POWERSHELLS = frozenset(("powershell", "pwsh"))
IEX = frozenset(("iex", "invoke-expression"))
RUNNERS = SHELLS | POWERSHELLS | IEX | {"cmd", "osascript"}
"""What runs a text that it is given: the shells, PowerShell with the command of its own for that,
and the one of a Mac."""

TAKING = {**dict.fromkeys(SHELLS, "oO --init-file --rcfile"), "osascript": "ls"}
"""The options of a shell that take the next word, in the form of `STARTS`."""

KEYWORDS = frozenset(("if", "then", "elif", "else", "while", "until", "do", "!", "{"))

CURL_VALUES = "AbcCDeEHmoPQrtuUwxyYz"
"""The options of curl with one letter that take a value and send nothing."""

_ENDING = re.compile(r"\.(?:bat|cmd|com|exe|ps1)$", re.IGNORECASE)
_UNQUOTED = re.compile(r"(?<![^\s;|&(])(?:[a-z]:|\\)\\[^\s'\";|&<>()]+", re.IGNORECASE)
"""How the file of a program ends on Windows, and a path of Windows that stands without quotes."""

_SWITCH = re.compile(r"(?:--?|/)([a-z?]+)$", re.IGNORECASE)
_TAKES = re.compile(r"(?:config|cus|encodeda|ex|inp|o|psc|settings|v|w)[a-z]*$|ea$|ep$|if$")
"""A switch of PowerShell, and those that take the next word and run nothing, however short."""

_RUNS = re.compile(r"(?:/+[a-z][^/]*)*?/+[ckr](.*)$", re.IGNORECASE | re.DOTALL)
_SIDE = r'(?:"[^"]*"|[^\s"])+'
_IF = re.compile(rf"\bif\s+(?:/i\s+)?(?:not\s+)?(?:(?:exist|defined|errorlevel)\s+{_SIDE}|"
                 rf"{_SIDE}\s*(?:==|\s(?:equ|neq|lss|leq|gtr|geq)\s)\s*{_SIDE})", re.IGNORECASE)
"""The options of cmd up to the one behind which stands what it runs, and a condition in that."""

_TYPED = re.compile(r"\s*(?:\$[\w:.]+\s*=|\[[A-Za-z]|\(?[A-Z][a-z]+-[A-Z])")
"""How a line begins that PowerShell can read and bash cannot."""
_TABLE = re.compile(r"@\w")
_ADDRESSED = (r"(?:callto|facetime(?:-audio)?|imessage|mailto|msteams|sips?|skype|sms(?:to)?|tel|"
              r"tg|whatsapp|xmpp):")
_WRITES = re.compile(_ADDRESSED, re.IGNORECASE)
"""An address behind which a letter, a message or a call to somebody begins."""
_OPENED = re.compile(rf"\bopen ?location\W*{_ADDRESSED}", re.IGNORECASE)
_RUN_BY_MAC = re.compile(r"""\bdo ?(?:shell ?)?script\W*?(["'])((?:(?!\1)[^\\]|\\.)*)""",
                         re.IGNORECASE | re.DOTALL)
_SAID = re.compile(r"""\"(?:[^\"\\]|\\.)*\"|'(?:[^'\\]|\\.)*'|(?:(?<!\w)--|\#|//)[^\n]*|"""
                   r"\(\*.*?\*\)", re.DOTALL)
_TOLD = re.compile(r"\b(?:post|send)\b", re.IGNORECASE)
"""What a text for `osascript` opens and what it has a shell run, its strings and comments, and the
word by which a program of the Mac is told in the rest of it to send something."""
_SHARE = re.compile(r"(?:\\\\|//)(?!(?:localhost|127\.0\.0\.1|wsl\.localhost|\?)[\\/])"
                    r"[\w.-]{2,}[\\/]", re.IGNORECASE)
"""A path on another computer as Windows writes it, and not one of the names for this one."""
_LINE = re.compile(r"""\"([^\"]*)\"|'([^']*)'|([^\s,'\"()]+)""")

_PYTHON = re.compile(r"(?:python[\d.]*w?|py)$")
_MODULE = re.compile(r"-[^-WX]*?m(.*)$", re.DOTALL)
_GIVEN = re.compile(r"-[^-WX]*?[cm]")
_ASSIGNED = re.compile(r"\w+=")
_PLAIN = re.compile(r"\+?[a-z][a-z-]*$")
_ADDRESS = re.compile(r"[a-z][a-z0-9+.-]*://", re.IGNORECASE)
_HERE = re.compile(r"(?:localhost|127(?:\.\d+){3}|\[::1\])(?:[:/]|$)")
_BODY = re.compile(r"^([^\n]*)<<-?[ \t]*(['\"]?)(\w+)\2([^\n]*)\n(.*?)^[ \t]*\3[ \t]*$",
                   re.MULTILINE | re.DOTALL)
_NUMBER = r"(?<![^\s;|&()])\d+(?=[<>])"
_PARTS = re.compile(rf"'[^']*'|\"(?:[^\"\\]|\\.)*\"|\\.|{_NUMBER}", re.DOTALL)
_PARTS_OF_CMD = re.compile(rf"\^.|{_NUMBER}", re.DOTALL)
"""What a line has beside its words: quotes, a sign that is kept from its meaning, the end of a line
among them, though not between apostrophes, and the number in front of a `>`, which says which
output goes there."""
_ENDS = set(";&|()\n")
_READS = ("GET", "HEAD", "OPTIONS", "DEFAULT")
"""The methods of HTTP that only read. The last is PowerShell's name for none at all."""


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
    run, in its words or at its input. A shell whose program nobody can read is one as well."""
    if _TYPED.match(text):
        return _inside("powershell", text, own)
    for words in _commands(text):
        for word in words:
            if f"'{word}'" in text:     # where a shell runs nothing
                continue
            if found := next(filter(None, (sends(one, own) for one in _substituted(word))), ""):
                return found
        if found := _sender(words, own):
            return found
    return ""


def _substituted(word: str) -> list[str]:
    """What a shell runs to put its output into a word: what stands between backticks, and in each
    `$(...)` up to the bracket that closes it, or to the end where none does."""
    found = word.split("`")[1::2]
    begins = word.find("$(")
    while begins >= 0:
        at = begins = begins + 2
        depth = 1
        while at < len(word) and depth:
            depth += {"(": 1, ")": -1}.get(word[at], 0)
            at += 1
        found.append(word[begins:at] if depth else word[begins:at - 1])
        begins = word.find("$(", at)
    return found


def _inside(name: str, text: str, own: Callable[[], int]) -> str:
    """The same for a text that a shell of Windows is given or `osascript` of a Mac, and nothing for
    any other program. In cmd a command can stand behind a condition, and behind an `@`, which keeps
    it from being shown."""
    if name == "osascript":
        given = (re.sub(r"\\(.)", r"\1", found[2]) for found in _RUN_BY_MAC.finditer(text))
        told = _TOLD.search(_SAID.sub(" ", text)) or _OPENED.search(text)
        return next(filter(None, (sends(one, own) for one in given)), name if told else "")
    if name in POWERSHELLS | IEX:
        typed = Text(text)
        found = (_sender(words, own, typed.sets) for words in typed.commands)
        return next(filter(None, found), "") or _by_object(typed)
    commands = _commands(_IF.sub("&", text), cmd=True) if name == "cmd" else []
    for words in filter(None, commands):
        words[0] = words[0].lstrip("@")
    return next(filter(None, (_sender(words, own) for words in commands)), "")


def _by_object(typed: Text) -> str:
    """The object with which a text for PowerShell sends, or nothing. It is one of `OBJECTS` that is
    named there, and so is one of its methods that send."""
    code = typed.code + "".join(f" .{name}={value}" for name, value in typed.sets)
    return next((found[0] for named, sends in OBJECTS
                 if (found := named.search(code)) and sends.search(code)), "")


def _commands(text: str, cmd: bool = False) -> list[Command]:
    """The commands of a line for a shell, each as its words without their quotes, with what it
    finds at its input. In `cmd` no semicolon ends a command, an apostrophe is no quote, and `^`
    stands where others have a backslash."""
    def body(found: re.Match) -> str:       # a text behind `<<END` is one behind `<<<`
        return f"{found[1]}<<<{shlex.quote(found[5])}{found[4]}\n"

    def part(found: re.Match) -> str:
        if found[0].isdigit():
            return ""
        return found[0] if found[0][0] == "'" else found[0].replace(f"{escape}\n", " ")

    escape, quotes = ("^", '"') if cmd else ("\\", "'\"")
    text = _BODY.sub(body, (_PARTS_OF_CMD if cmd else _PARTS).sub(part, text))
    text = _UNQUOTED.sub(_with_slashes, text)
    lexer = shlex.shlex(text, posix=True, punctuation_chars=";&|()<>\n")
    lexer.whitespace, lexer.whitespace_split, lexer.commenters = " \t\r;"[:3 + cmd], True, ""
    lexer.escape, lexer.quotes = escape, quotes
    try:
        tokens = list(lexer)
    except ValueError:      # a quote that nothing closes: a shell would wait, and this looks closer
        return _commands(re.sub(f"[{re.escape(quotes + escape)}]", " ", text), cmd)
    words = Command()
    commands = [words]
    names_a_file = ""
    around: list[Command | None] = []       # of each open bracket the command that goes on behind
    for token in tokens:
        if not token or not set(token) <= _ENDS | {"<", ">"}:
            if names_a_file == "<<<":
                words.reads = token
            elif not names_a_file:
                words.append(token)
            names_a_file = ""
            continue
        for sign in re.findall(r"[()]|[^()]+", token):
            goes_on = None
            if sign == "(":
                put_in = names_a_file or "".join(words[-1:]).endswith("$")
                around.append(words if put_in else None)
            elif sign == ")" and around:
                goes_on = around.pop()
            names_a_file = sign if "<" in sign or ">" in sign else ""
            if "<" in sign:
                words.reads = UNREAD
            if goes_on is not None:
                words = goes_on
            elif not names_a_file:
                before, words = words, Command()
                if sign.strip("\n") in ("|", "|&"):
                    words.reads = before.writes()
                commands.append(words)
    return commands


def _with_slashes(path: re.Match) -> str:
    """A path of Windows with separators that every shell leaves alone. In bash each backslash of a
    path without quotes has to be written twice, and whoever does not think of that writes one."""
    doubled = all(len(run) % 2 == 0 for run in re.findall(r"\\+", path[0]))
    return path[0].replace("\\\\" if doubled else "\\", "/")


def _name(word: str) -> str:
    """The name of a program as Windows reads it: what stands behind the last separator of either
    kind, without the ending of a program. Its letters stay as they are, for whoever reads of it."""
    return _ENDING.sub("", re.split(r"[/\\]", word)[-1])


def _sender(words: list[str], own: Callable[[], int],
            sets: list[tuple[str, str]] | None = None) -> str:
    """The program that reaches somebody else in the words of one command, or nothing. `sets` is
    what the text sets in which PowerShell has them, and None in every other shell."""
    reads = getattr(words, "reads", None)
    words = [word.strip("`") for word in words]
    while words:
        first, words = words[0], words[1:]
        if first.lower() in KEYWORDS or _ASSIGNED.match(first):
            continue
        shown = _name(first)
        name = shown.lower()        # a name in capitals is the same program on Windows and macOS
        if name == "eval":
            return sends(" ".join(words), own)
        if name in RUNNERS or _PYTHON.match(name):
            given = _program(name, words)
            given = reads if given is None else given
            if given is UNREAD:
                return shown
            if name in RUNNERS:
                return (sends if name in SHELLS else partial(_inside, name))(given or "", own)
            words = _module(words)
            continue
        if name in OPENERS and any(map(_WRITES.match, words)):
            return shown
        if name in STARTERS:
            words = _started(words, sets is not None)
            continue
        if name in ("runuser", "su"):
            found = sends(_for_su(words), own)
            if found or not any(word.startswith(("-u", "--user")) for word in words):
                return found        # and otherwise runuser starts the program behind its options
        if name in STARTS:
            if name == "command" and words[:1] in (["-v"], ["-V"]):     # which asks where one is
                return ""
            words = _behind(STARTS[name], words)[name == "timeout":]
            reads = None if name == "xargs" else reads      # which makes words of its input
            continue
        if name == "find":
            return next(filter(None, (_sender(words[at + 1:], own)
                                      for at, word in enumerate(words)
                                      if word in ("-exec", "-execdir", "-ok", "-okdir"))), "")
        given = _given(words, sets or [])
        alias = sets is not None and first.lower() in ("curl", "wget")
        if alias:       # whose option -T sends a file, and this only says how long to wait
            words = [word for word in words if _parameter([word], "timeoutsec", "disablekeepalive",
                                                          least=3) is None]
        said = " ".join(filter(_PLAIN.match, words))
        gone = (name in SENDERS or name in BY_WORD and _says_so(said)
                or name in PUBLISHES and _publishes(name, words)
                or name in READING and not _only_reads(name, words)
                or name == "rsync" and any(map(_names_a_host, words))
                or name in ("curl", "wget") and _uploads(name, words) and _elsewhere(words, own)
                or (name in WEB or alias) and _changes(given, 3 if alias else 1)
                and _elsewhere(given, own)
                or sets is not None and name.startswith(("publish-", "send-"))
                or name == "start-bitstransfer"
                and (_parameter(given, "transfertype") or "").lower().startswith("u")
                or name == "bitsadmin" and "/upload" in map(str.lower, words)
                or name in COPIES and _to_a_share(name, given)
                or name in THERE and (_parameter(given, *COMPUTER) is not None
                                      or "".join(given[:1])[:1].isalnum() and not THERE[name]))
        return shown if gone else ""
    return ""


def _program(name: str, words: list[str]) -> Any:
    """What a shell of any kind or a Python is given to run: a text, `UNREAD` for one that nobody
    can read, and None where it stands at its input. For a file it is an empty text, and so it is
    for whatever a Python is given."""
    if name in POWERSHELLS:
        return _for_powershell(name, words)
    if name == "cmd":
        return _for_cmd(words)
    if name in IEX:
        return " ".join(word for word in words if word[:1] != "-") or None
    behind = _behind(TAKING.get(name, "WX"), words)
    options = words[:len(words) - len(behind)]
    if name in SHELLS:
        letters = "".join(word for word in options if word[:1] == "-" != word[1:2])
        if "c" in letters:      # the text stands behind all options: `bash -c -e TEXT`
            return "".join(behind[:1])
        return "" if behind and "s" not in letters else None
    told = [word[2:] or "".join(words[at:at + 1])
            for at, word in enumerate(words, 1) if word[:2] == "-e"]
    if told or any(map(_GIVEN.match, options)):
        return "\n".join(told)
    return "" if behind and "-" not in options else None


def _for_su(words: list[str]) -> str:
    """What `su` or `runuser` has the shell of another user run, or nothing. The option for it can
    also stand behind the name of that user."""
    for at, word in enumerate(words, 1):
        if found := re.match(r"(?:--(?:session-)?command(?:=|$)|-[A-Za-z]*?c)", word):
            return word[found.end():] or "".join(words[at:at + 1])
    return ""


def _for_cmd(words: list[str]) -> str | None:
    """What cmd is given to run with `/c` or `/k`, or None. Of several words, one with a blank gets
    its quotes again: a program of Windows is started with a line and not with words."""
    for at, word in enumerate(words):
        if found := _RUNS.match(word):
            given = [*filter(None, found.groups()), *words[at + 1:]]
            return " ".join(f'"{one}"' if " " in one and len(given) > 1 else one for one in given)
    return None


def _for_powershell(name: str, words: list[str]) -> Any:
    """What PowerShell is given to run, with `-Command`, in base64 with `-EncodedCommand`, or
    without a switch. It takes a switch that is shortened, and one with a slash. The rest is as
    `_program` has it."""
    at, told = 0, False
    while found := _SWITCH.match("".join(words[at:at + 1]).translate(ALIKE)):
        switch, at = found[1].lower(), at + 1
        if "commandwithargs".startswith(switch) or switch == "cwa":
            told = True
            break
        if "encodedcommand".startswith(switch) or switch == "ec":
            coded = "".join(words[at:at + 1])
            try:
                return base64.b64decode(coded, validate=True).decode("utf-16-le")
            except ValueError:
                return UNREAD
        at += _TAKES.match(switch) is not None
    # What stands here is a file behind `-File`, and without a switch the commands for Windows
    # PowerShell, or a file for a newer one. A dash is the input, and so is nothing at all.
    text = " ".join(words[at:])
    if text in ("", "-"):
        return None
    file = not told and (name == "pwsh" or words[at].lower().endswith(".ps1"))
    return "" if file else text


def _given(words: list[str], sets: list[tuple[str, str]]) -> list[str]:
    """The words of a command of PowerShell, with each parameter and its value on their own. For a
    table that it is given, `@name`, stands what the text sets by names long enough to be meant. A
    table that the text does not have could hold a body."""
    if any(map(_TABLE.match, words)):
        told = [part for name, value in sets if len(name) > 2 for part in (f"-{name}", value)]
        words = [*words, *(told or ("-Body", ""))]
    return [part for word in words
            for part in (word.split(":", 1) if word[:1] == "-" else [word])]


def _parameter(words: list[str], *names: str, least: int = 1) -> str | None:
    """The word behind the first parameter of a command of PowerShell that is one of `names`, or
    None without one. PowerShell takes a name that is shortened, here to no less than `least`
    letters."""
    for at, word in enumerate(words):
        given = word[1:].lower()
        if word[:1] == "-" and len(given) >= least and any(
                name.startswith(given) for name in names):
            return "".join(words[at + 1:at + 2])
    return None


def _changes(words: list[str], least: int) -> bool:
    """Whether a call of Invoke-RestMethod or Invoke-WebRequest sends a body, a file or a form, or
    asks for a change."""
    method = _parameter(words, "method", "custommethod", "cm", least=least) or "GET"
    return (method.upper() not in _READS
            or _parameter(words, "body", "infile", "form", least=least) is not None)


def _started(words: list[str], typed: bool) -> list[str]:
    """The program behind `start` of cmd or `Start-Process` of PowerShell, and its words. cmd takes
    options with a slash and a title before it. PowerShell, for which this is `typed`, hands on one
    line, in which a blank parts two words wherever it stood before."""
    found: list[str] = []
    at = 0
    while at < len(words):
        word, at = words[at], at + 1
        takes = _parameter([word], *STARTED_WITH, least=3) is not None
        if takes or _parameter([word], *STARTED, least=3) is not None:
            at += takes
        elif not found and (not word or re.fullmatch(r"/\w+|[^/\\]* [^/\\]*", word)):
            at += word.lower() == "/d"
        elif typed and found:
            found += ["".join(parts) for parts in _LINE.findall(word.removeprefix("@"))]
        else:
            found.append(word)
    return found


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


def _behind(options: str, words: list[str]) -> list[str]:
    """The words behind the options of a program. Of its `options` those take the next word that end
    with one of the letters in front, and the long ones behind these."""
    letters, *long = options.split(" ")
    at = 0
    while at < len(words) and words[at].startswith("-"):
        takes = words[at] in long or words[at][:2] != "--" and words[at][-1] in letters
        at += 1 + takes
    return words[at:]


def _publishes(name: str, words: list[str]) -> bool:
    """Whether a program of `PUBLISHES` does. For git its first word says so: `git stash push` stays
    on this computer. Any other one also does with the option `--push`: `docker buildx build`."""
    named = PUBLISHES[name].split()
    if name == "git":
        return "".join(_behind(OF_GIT, words)[:1]) in named
    return any(word in named or word.partition("=")[0] == "--push" for word in words)


def _only_reads(name: str, words: list[str]) -> bool:
    """Whether a call of a program of `READING` only reads. Its verb says that, at the place where
    it stands. Any other word can be a name: `kubectl delete deployment logs`. What cannot be told
    does not count as reading. So it is with an option before the verb that nobody here knows, whose
    value could be taken for the verb, and with `--help` behind another option, whose value it can
    be."""
    if words[-1:] in (["--help"], ["--version"]):
        return not any(word.startswith("-") for word in words[:-1])
    at = 0
    while at < len(words) and words[at].startswith("-"):
        if words[at] not in VALUED | ALONE and "=" not in words[at]:
            return False
        at += 2 if words[at] in VALUED else 1
    first = itertools.takewhile(lambda word: not word.startswith("-"), words[at:])
    return READING[name].match(" ".join(first)) is not None


def _names_a_host(word: str) -> bool:
    """Whether one side of rsync is on another computer: `shop:returns/`, and not `./12:30/`."""
    return ":" in word.partition("/")[0] and not word.startswith("-") and not _HERE.match(word)


def _to_a_share(name: str, words: list[str]) -> bool:
    """Whether a copy goes to a share of another computer. Whoever fetches something from one only
    reads. The target stands last, but robocopy has the names of files behind it."""
    target = _parameter(words, "destination", least=3)
    if target is None:
        named = [word for word in words
                 if word[:1] != "-" and not re.fullmatch(r"//?\w+(?::.*)?", word)]
        target = "".join(named[1:2] if name == "robocopy" else named[1:][-1:])
    return _SHARE.match(target) is not None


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
        if method and method.upper() not in _READS:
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
        chat, text = given.get("session_id"), given.get("user_message")
        if turn := turn_of(text):
            turns[chat] = turn
        elif not _BY_HERMES.match(str(text)):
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
        with contextlib.suppress(Exception):        # a server that does not say it changes nothing
            if over := _over(settings(), turn):
                why = STOPPED if over == "stopped" else ENDED
                return {"action": "block", "message": NOTHING_MORE.format(why=why)}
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


def _over(settings: dict, turn: int) -> str:
    """The server's word for why nothing more is to be done in a turn, or nothing while it goes on.
    Hermes works on in its gateway where nothing could interrupt it."""
    return json.loads(Server(settings).about_job(f"autopilot/turn/{turn}", A_MOMENT,
                                                 handed_on=False))["over"]


def _holds(settings: dict, turn: int, what: str) -> bool:
    """Whether a yes of the person holds in a turn, as the server says, which keeps what was
    refused."""
    answer = Server(settings).to_job("autopilot/reach", {"turn": turn, "what": what[:100]}, SECONDS)
    return json.loads(answer)["yes"] is True
