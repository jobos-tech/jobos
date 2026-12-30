"""The reader's way into the person's own browser.

The reader works in the browser the person is signed in with, in a tab the person does not
see. Everything it does there goes through the `Browser` interface of this module: list its
tabs, open one, load an address, run a script, make the tab draw, click, press a key. Nothing
outside this module knows which program stands behind the interface, so that another way into
the browser can take its place.

Three rules hold for every implementation, and the functions below the interface keep them
in one place:

- An error is a `BrowserError` with a reason code and one sentence for a person. The sentence
  never holds a word of a page, and never the address of a browser's debugging connection:
  whoever reads such an address can drive the browser.
- What a script returns is a JSON value in which every string can be written as UTF-8.
- Frames are counted in `frames`, so that a computer on which a hidden tab draws slowly can
  be told from one on which it draws at once.

`ChromeUse`, in the second half of this module, is the implementation: it asks the program
`chrome-use`, which a person installs with its extension for Chrome.
"""

from __future__ import annotations

import base64
import contextlib
import hashlib
import json
import math
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterator, Mapping, Protocol

from jobos import files, paths, programs
from jobos.client.reader.redraw import Redraw


class BrowserError(Exception):
    """The way into the browser failed. `code` is a reason code of the pass."""
    code: str       # not_installed, too_old, not_connected, busy, deadline, refused,
                    # closed, replaced, unloaded, script, failed
    message: str    # one sentence for a person; never a word of a page

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = mask(message)
        super().__init__(self.code, self.message)

    def __str__(self) -> str:
        return self.message


@dataclass(frozen=True)
class Tab:
    id: str         # the browser's own identifier of the tab; nobody else reads it
    url: str
    title: str
    loaded: bool    # False for a tab the browser has unloaded to save memory


class Browser(Protocol):
    deadline: float | None      # a time.monotonic() value; every step ends there with
                                # BrowserError("deadline", ...). The pass sets it.
    frames: dict                # {"asked": int, "late": int, "worst": float,
                                #  "redraws": int, "redraw": str}

    def tabs(self) -> list[Tab]: ...             # this session's tabs, as they are now
    def open(self, url: str) -> Tab: ...         # a new tab of the session, never shown
    def close(self, tab: Tab) -> None: ...
    def load(self, tab: Tab, url: str) -> None: ...   # http, https, about:blank only
    def evaluate(self, tab: Tab, script: str, argument: Any = None,
                 seconds: float = 10.0) -> Any: ...
    def frame(self, tab: Tab, seconds: float = 25.0) -> float: ...
                                # how long the tab took to draw a frame. The browser gives up
                                # one that does not come after 25 seconds, and nothing else
                                # is asked of the session's tabs until then
    def click(self, tab: Tab, selector: str, right: bool = False) -> None: ...
    def key(self, tab: Tab, key: str) -> None: ...
    def end(self) -> None: ...                   # close this session and its tabs


LATE = 0.25
"""Seconds after which a frame counts as late. A tab whose window draws answers sooner."""

NOT_SHOWN = "(an address that is not shown)"

_DEBUGGING_ADDRESS = re.compile(r"wss?://[^\s\"'<>]+", re.IGNORECASE)
_LOADABLE = re.compile(r"https?://\S+|about:blank", re.IGNORECASE)

KINDS = frozenset((
    # The kinds of exception the language defines.
    "Error", "AggregateError", "EvalError", "RangeError", "ReferenceError", "SyntaxError",
    "TypeError", "URIError",
    # The names a browser gives to the exceptions of its own interfaces.
    "DOMException", "AbortError", "ConstraintError", "DataCloneError", "DataError",
    "EncodingError", "HierarchyRequestError", "InUseAttributeError", "IndexSizeError",
    "InvalidAccessError", "InvalidCharacterError", "InvalidModificationError",
    "InvalidNodeTypeError", "InvalidStateError", "NamespaceError", "NetworkError",
    "NoModificationAllowedError", "NotAllowedError", "NotFoundError", "NotReadableError",
    "NotSupportedError", "OperationError", "QuotaExceededError", "ReadOnlyError",
    "SecurityError", "TimeoutError", "TransactionInactiveError", "TypeMismatchError",
    "URLMismatchError", "UnknownError", "VersionError", "WrongDocumentError",
))
"""The kinds of exception that an error's sentence may name. An exception's name is the
page's to choose, so a name outside this list is not repeated."""


def mask(text: Any) -> str:
    """`text` without any address of a browser's debugging connection.

    Such an address is a WebSocket address with a path that cannot be guessed, and the path
    is all that protects the connection.
    """
    return _DEBUGGING_ADDRESS.sub(NOT_SHOWN, str(text))


def script_error(kind: Any = "") -> BrowserError:
    """The error for a script that ended with an exception of the kind `kind`."""
    if isinstance(kind, str) and kind in KINDS:
        return BrowserError("script",
                            f"A script in the page ended with an exception of the kind {kind}.")
    return BrowserError("script", "A script in the page ended with an exception.")


def refusal() -> BrowserError:
    """The error for a tab that is not the reader's to work in."""
    return BrowserError("refused", "The tab is not one of the reader's own: the reader's "
                                   "session in the browser does not list it.")


def closed() -> BrowserError:
    """The error for a tab of the reader's that the person has closed."""
    return BrowserError("closed", "The tab was closed in the browser, so the reader has let "
                                  "go of it.")


def replaced() -> BrowserError:
    """The error for a tab that is no longer the one a caller holds. A browser gives a tab
    that it unloads another identifier, a session that has ended has none of its tabs any
    more, and what else can stand in a tab's place has not all been seen. The caller lists
    the tabs anew and finds its page by the address, or opens it again."""
    return BrowserError("replaced", "The tab is no longer the one the reader held: the "
                                    "browser has unloaded it since or has another in its "
                                    "place, or the reader's session there has ended.")


def unloaded() -> BrowserError:
    """The error for a frame of a tab that the browser has unloaded at some time, and for a
    click in it. Its page can be loaded again, but the tab then has no size before somebody
    looks at it. The caller closes it and opens the address in a new tab."""
    return BrowserError("unloaded", "The browser has unloaded the tab to save memory, and such "
                                    "a tab has no size while it is hidden: it draws no frame, "
                                    "and a click in it hits nothing.")


def out_of_time(doing: str) -> BrowserError:
    """The error for a step that the pass's deadline left no time for."""
    return BrowserError("deadline", f"The time of this pass was up before it could {doing}.")


def check_address(url: Any) -> None:
    """Raise a `BrowserError` unless `url` is an address the reader may load: http, https or
    the blank page. The sentence does not repeat the address, which can hold a credential."""
    if not isinstance(url, str) or not _LOADABLE.fullmatch(url):
        raise BrowserError("failed", "Only http and https addresses and the blank page are "
                                     "loaded in the reader's tabs.")


def whole(value: Any) -> Any:
    """`value`, a JSON value, with every lone surrogate in its strings replaced.

    A page's strings are UTF-16 and may hold half of a character, for one where a text was
    cut at a length. Such a string cannot be written as UTF-8, so the half becomes U+FFFD.
    """
    if isinstance(value, str):
        try:
            value.encode("utf-8")
        except UnicodeEncodeError:
            return value.encode("utf-16-le", "surrogatepass").decode("utf-16-le", "replace")
        return value
    if isinstance(value, list):
        return [whole(item) for item in value]
    if isinstance(value, dict):
        return {whole(key): whole(item) for key, item in value.items()}
    return value


def new_frames(redraw: str = "off:system") -> dict:
    """A browser's count of frames before the first one: the value of `Browser.frames`."""
    return {"asked": 0, "late": 0, "worst": 0.0, "redraws": 0, "redraw": redraw}


def count_frame(frames: dict, seconds: float) -> None:
    """Count one frame that took `seconds`, whether it came or was given up."""
    frames["asked"] += 1
    if seconds > LATE:
        frames["late"] += 1
    frames["worst"] = max(frames["worst"], round(seconds, 3))


PAGE = "https://github.com/leeguooooo/chrome-use"
"""Where the program `chrome-use` and its extension for Chrome come from."""

MINIMUM = (1, 7, 4)
"""The oldest release of the tool that is accepted, on every system. An older one on Windows
refuses every command of a session that had tabs when the browser was closed. Releases before
it also changed what the tool does with a tab that the browser unloads, replaces or restores,
and this module was never tried with a much older one."""

GROUP = "JobOS"
"""The title of the tab group in which the reader's tabs stand."""

SWITCHES = {
    "AGENT_BROWSER_KEEP_HIDDEN": "1",           # a tab stays hidden and without focus
    "AGENT_BROWSER_NO_AUTO_OPEN": "1",          # no page or store is opened to set it up
    "CHROME_USE_NO_BROWSER_SCAN": "1",          # the computer is not searched for browsers
    "CHROME_USE_NO_UPDATE_CHECK": "1",          # no newer release is looked for
    "AGENT_BROWSER_NO_UPDATE_CHECK": "1",       # the same, by the name the tool had earlier
    "CHROME_USE_NO_UPDATE_NOTICE": "1",         # and none is announced
    "CHROME_USE_AUTO_UPGRADE": "0",             # the program is not replaced in place
    "AGENT_BROWSER_NO_SKILL": "1",              # none of its instruction files are installed
    "AGENT_BROWSER_SITES_NO_AUTO_UPDATE": "1",  # its scripts for single sites are not renewed
    "AGENT_BROWSER_NO_REPORT_HINTS": "1",       # no advice to report a fault
    "AGENT_BROWSER_TIMING": "0",                # an answer carries no timing
    "AGENT_BROWSER_GROUP_CLEANUP_MS": "0",      # idle tabs are not put to sleep or closed
    "AGENT_BROWSER_IDLE_TIMEOUT_MS": "0",       # its background process does not end when idle
}
"""What every start of the tool is told: to keep the reader's tabs hidden, and to do nothing
by itself. Left to itself the tool can open a page in the person's browser, replace its own
program between two steps, and close the tabs of a session that it takes for abandoned. It
also ends a session's background process after ten minutes without a command. The session's
tabs stay open then, but they leave their tab group until the next command, so the group's
label in the person's window would go and come with every pause of the reader."""

SYSTEM = ("SYSTEMROOT", "SYSTEMDRIVE", "PATH", "PATHEXT", "TEMP", "TMP", "USERPROFILE",
          "USERNAME", "APPDATA", "LOCALAPPDATA", "PROGRAMFILES", "PROGRAMDATA", "COMPUTERNAME")
"""What a program on Windows needs of the environment to find the system's files, its own
and the person's."""

CLOSED = "Chrome is closed, or the chrome-use extension in it is not connected."
NO_WINDOW = "Chrome has no open window in which the reader could keep its tabs."

NO_PROCESS = "no running daemon"
"""What the tool says when it is asked for every tab of the browser under a session of which
it has a record and no background process. It lists nothing then, and begins no process."""

NO_ANSWER = "action_outcome_unknown"
"""What the tool says of a command that did not reach the browser. The background process of a
session outlives the browser. Asked for every tab after the browser was started again, it says
this each time, until a command of another kind has connected it anew."""

_NOT_CONNECTED = re.compile(r"is(?:n't| not) connected|not accepting connections|"
                            r"extension is(?:n't| not) (?:running|installed)|"
                            r"\bdisconnected\b",      # and not ERR_INTERNET_DISCONNECTED
                            re.IGNORECASE)
_OUT_OF_TIME = re.compile(r"timed out|timeout after", re.IGNORECASE)
_REPEATS_THE_PAGE = frozenset(("selector_ambiguous", "element_not_found", "element_occluded",
                               "stale_ref", "kept_ref_unverified"))
"""The tool's own codes for refusals whose words repeat what stands in the page, or the
selector that was looked for there."""

SCRIPT = "run a script"
"""What the step that runs a script is called in a sentence. `fault` knows the step by it."""

MATCHES = ("(selector) => {\n"
           "  try {\n"
           "    return document.querySelectorAll(selector).length;\n"
           "  } catch (error) {\n"
           "    return -1;\n"
           "  }\n"
           "}")
"""A script that counts the elements a selector matches. It answers -1 for a selector that
the page cannot read, and the tool then says what is wrong with it."""

CHANGE = """() => {
  const root = document.documentElement;
  for (const left of root.getAnimations()) {
    if (left.id === "jobos-frame") left.cancel();
  }
  const own = Number(getComputedStyle(root).opacity);
  const other = own > 0.5 ? own - 0.001 : own + 0.001;
  const change = root.animate(null, 1000);
  change.id = "jobos-frame";
  change.pause();
  let drawn = 0, before = 0;
  const draw = () => {
    if (change.playState === "idle") return;
    drawn += 1;
    if (drawn === 6) change.effect.setKeyframes({opacity: [own, other]});
    if (drawn >= 6) change.currentTime = drawn % 2 ? 999 : 0;
    requestAnimationFrame(draw);
  };
  requestAnimationFrame(draw);
  const end = () => {
    change.cancel();
    clearInterval(look);
    clearTimeout(last);
  };
  const look = setInterval(() => {
    if (drawn && drawn === before) end();
    before = drawn;
  }, 1000);
  const last = setTimeout(end, 30000);
}"""
"""A script that gives a page something to draw. A picture of a hidden tab is made of the next
frame in which something in its page has changed, and a page that stands still has none.

The browser gives the page its turns to draw while a picture is waited for. From the sixth of
them on, the script turns the opacity of the whole page by a thousandth and back, which nobody
sees. A page that draws by itself has its picture before that, and is left alone. An animation
that stands still and is set from turn to turn does it, so that nothing is written into the
page. It is taken back once the turns have ended, as they do when the picture has been taken;
by the script of the next frame, where that comes sooner; and after thirty seconds at the
latest."""

FRAME = 25.0
"""Seconds after which the tool gives up a frame that does not come. Its help names no switch
for them, and its general time limit for a step does not change them."""

BEYOND = 5.0
"""Seconds that a frame is waited for beyond those, so that the tool gives it up and not this
caller."""

_REF = re.compile(r"t[0-9]+")
_TARGET = re.compile(r"[0-9A-Fa-f]{32}")
_KEY = re.compile(r"[A-Za-z0-9]+(?:\+[A-Za-z0-9]+)*")
_ADDRESS = re.compile(r"wss?://(127\.0\.0\.1|localhost|\[::1\]):(\d+)/")

_CALL = ("(async () => {\n"
         "  try {\n"
         "    const value = await (\n",
         "\n"
         "    )(JSON.parse(atob(\"",
         "\")));\n"
         "    return JSON.stringify({ok: true, value: value});\n"
         "  } catch (error) {\n"
         "    let kind = \"\";\n"
         "    try { kind = String(error.name); } catch (unnamed) { kind = \"\"; }\n"
         "    return JSON.stringify({ok: false, kind: kind});\n"
         "  }\n"
         "})()\n")
"""What stands before the script, between it and its argument, and after the argument."""


def program(given: str | os.PathLike | None = None, env: Mapping[str, str] | None = None,
            platform: str | None = None, home: Path | str | None = None) -> list[str] | None:
    """The command of the browser tool on this computer, or None where there is none.

    A path that is given is the program, and where it holds none nothing else is taken for
    it. Without one, `chrome-use` is looked for on the `PATH` of `env` and then in the places
    where the tool's own installer puts it.
    """
    env = os.environ if env is None else env
    if given is not None:
        return [str(given)] if os.path.isfile(given) else None
    found = programs.which("chrome-use", env.get("PATH", ""))
    if found:
        return [found]
    platform = sys.platform if platform is None else platform
    for place in places(platform, Path.home() if home is None else Path(home), env):
        if place.is_file():
            return [str(place)]
    return None


def places(platform: str, home: Path, env: Mapping[str, str]) -> list[Path]:
    """Where the tool's own installer puts the program on the system `platform`."""
    if platform == "win32":
        local = env.get("LOCALAPPDATA")
        base = Path(local) if local else home / "AppData" / "Local"
        return [base / "Programs" / "chrome-use" / "chrome-use.exe"]
    return [home / ".local" / "bin" / "chrome-use", Path("/usr/local/bin/chrome-use")]


def session_name(job: str) -> str:
    """The name of the tool's session for the job `job`.

    The name stands on command lines and in the names of files. A job's short name is part
    of it only where it has the form of one; anything else is named by a digest.
    """
    if isinstance(job, str) and re.fullmatch(r"[a-z0-9][a-z0-9-]{0,62}", job):
        return f"jobos-{job}"
    return "jobos-" + hashlib.sha256(str(job).encode("utf-8", "replace")).hexdigest()[:12]


def environment(session: str | None, home: Path | str, env: Mapping[str, str],
                platform: str) -> dict[str, str]:
    """The whole environment of one start of the tool.

    Nothing of `env`, the environment JobOS itself runs in, reaches the tool but what a
    program on Windows cannot do without, so that no variable of a shell or of a service can
    change what the tool does. `home` is where the tool keeps its files.
    """
    closed = dict(SWITCHES, HOME=str(home), LANG="C.UTF-8")
    if platform == "win32":
        closed.update({name: env[name] for name in SYSTEM if name in env})
    else:
        closed["PATH"] = "/usr/bin:/bin"
    if session:
        closed["AGENT_BROWSER_SESSION"] = session
    return closed


def quiet(system: str | None = None) -> dict:
    """What a start of a program is given so that Windows opens no console window for it."""
    if (os.name if system is None else system) != "nt":
        return {}
    return {"creationflags": getattr(subprocess, "CREATE_NO_WINDOW", 0x08000000)}


def accepts(home: Path | str) -> bool:
    """Whether the tool's connection to the browser accepts a connection.

    While the browser runs with the extension connected, a helper program of the tool that
    the extension starts listens on a port of this computer. The tool notes the address in a
    file of its directory under `home`, the one whose name ends in `-cdp-url`. The file can
    outlive what wrote it, so the port is tried. The address is a secret, since whoever reads
    it can drive the browser: it is used here and goes nowhere else. Only this computer is
    ever connected to, whatever the file says.
    """
    for name in (".chrome-use", ".agent-browser"):      # the second is the tool's earlier name
        directory = Path(home) / name
        try:
            noted = sorted(file for file in os.listdir(directory) if file.endswith("-cdp-url"))
            said = (directory / noted[0]).read_text(encoding="utf-8")
        except (OSError, ValueError, IndexError):
            continue
        found = _ADDRESS.match(said.strip())
        if not found:
            return False
        host = "::1" if found.group(1) == "[::1]" else "127.0.0.1"
        try:
            with socket.create_connection((host, int(found.group(2))), timeout=1):
                return True
        except (OSError, OverflowError, ValueError):
            return False
    return False


def version_of(said: str) -> tuple[int, ...] | None:
    """The version in what the tool prints when asked for it: the second word of the first
    line. None where that is no version."""
    words = (said.strip().splitlines() or [""])[0].split()
    if (len(words) >= 2 and words[0] == "chrome-use"
            and re.fullmatch(r"[0-9]+(?:\.[0-9]+){1,3}", words[1])):
        return tuple(int(part) for part in words[1].split("."))
    return None


def fault(doing: str, said: str, code: str = "") -> tuple[str, str]:
    """The reason code and the sentence for what the tool said when it did not `doing`.

    `said` is the tool's message and `code` its own code for it, where it gave one. An
    exception of a script comes first, because the rest of such a message is the page's and
    can say anything. The tool's words are repeated only for a failure of no other kind, and
    not where the tool's code says that they repeat the page. They are not repeated for the
    step that runs a script either: of every other step the tool speaks about itself, and of
    this one it can speak in the page's words.
    """
    if said.startswith("Evaluation error"):
        error = script_error(said.partition(":")[2].partition(":")[0].strip())
    elif code in _REPEATS_THE_PAGE:
        error = BrowserError("failed", f"The browser tool refused to {doing} ({code}).")
    elif "does not own it" in said or "Refusing to act on" in said:
        error = refusal()
    elif code == "profile_not_open" or "profile not open" in said:
        error = BrowserError("not_connected", NO_WINDOW)
    elif _NOT_CONNECTED.search(said):
        error = BrowserError("not_connected", CLOSED)
    elif code == "timeout" or _OUT_OF_TIME.search(said):
        error = BrowserError("deadline",
                             f"The browser did not {doing} in the time its tool gives it.")
    elif NO_PROCESS in said:
        error = BrowserError("failed", f"The browser tool could not {doing}: it has no "
                                       "background process for the reader's session.")
    elif doing == SCRIPT:
        error = BrowserError("failed", f"The browser tool could not {doing}, and what it said "
                                       "of the reason is not repeated here: it can be the "
                                       "page's words.")
    else:
        error = BrowserError("failed", f"The browser tool could not {doing}: {_short(said)}")
    return error.code, error.message


def source(script: str, argument: Any = None) -> str:
    """What the page is given to run for `script` and its `argument`.

    The script stands in it as it is. The argument stands in it as JSON in base64, which the
    page decodes and parses: a text of letters, digits and three signs cannot end a string
    or begin a statement, so nothing of an argument is ever read as a script. What the page
    answers is JSON as well, made in the page, so that it is the language's own rule what
    becomes of a value that JSON does not know. An exception is answered by its name.
    """
    data = json.dumps(argument, allow_nan=False).encode("ascii")
    return _CALL[0] + script + _CALL[1] + base64.b64encode(data).decode("ascii") + _CALL[2]


def _short(said: str) -> str:
    """The beginning of what the tool said, on one line and without any debugging address.
    The address is taken out before the cut: half of one does not show what it is."""
    return " ".join(mask(said).split())[:200]


def _answer(printed: str) -> dict | None:
    """The tool's answer in what it printed: the last line that is a JSON object.

    A line ends at a line feed and nowhere else. JSON lets U+2028, U+2029 and U+0085 stand
    in a text as they are, and an answer that carries a page's text can hold them: cut at
    every character that Unicode takes for the end of a line, such an answer would fall
    into pieces of which none is JSON. A carriage return before the line feed is white
    space to JSON, and so no part of the answer.
    """
    for line in reversed(printed.split("\n")):
        found = _parsed(line)
        if isinstance(found, dict):
            return found
    return None


def _parsed(text: Any) -> Any:
    """The JSON value that `text` holds, or None where it holds none."""
    if not isinstance(text, str):
        return None
    try:
        return json.loads(text)
    except ValueError:
        return None


def _made(make: Callable[[], Any], what: str) -> Any:
    """What `make()` returns, which makes a directory of the reader's own. Where the system
    refuses, the caller gets the error that the interface promises and no other: its
    sentence says that `what` could not be made, and the system's reason."""
    try:
        return make()
    except OSError as error:
        reason = error.strerror or type(error).__name__
    raise BrowserError("failed", f"{what} could not be made: {reason}.")


def _left(directory: Path) -> list[Path]:
    """The directories that earlier frames left in `directory`, as far as it can be listed."""
    try:
        return [directory / name for name in os.listdir(directory)
                if name.startswith("frame-")]
    except OSError:
        return []


def _is_own(row: Any) -> bool:
    """Whether `row` of the tool's list of every tab is a tab of the asking session's own,
    with a name and an identifier of the forms that the tool and the browser give them."""
    if not isinstance(row, dict):
        return False
    owner, name, target = row.get("owner"), row.get("tabId"), row.get("targetId")
    return (isinstance(owner, dict) and owner.get("kind") == "self"
            and isinstance(name, str) and _REF.fullmatch(name) is not None
            and isinstance(target, str) and _TARGET.fullmatch(target) is not None)


def _center(box: dict) -> tuple[str, str] | None:
    """The middle of the element in `box`, in whole pixels of the page as the tool takes a
    place for the pointer. None where the box gives no place on the page: a number below
    zero would also be read as an option on the tool's command line."""
    x, y = box.get("centerX"), box.get("centerY")
    if x is None and y is None:
        try:
            x, y = box["x"] + box["width"] / 2, box["y"] + box["height"] / 2
        except (KeyError, TypeError):
            return None
    for number in (x, y):
        if (isinstance(number, bool) or not isinstance(number, (int, float))
                or not math.isfinite(number) or number < 0):
            return None
    return str(math.floor(x + 0.5)), str(math.floor(y + 0.5))


class ChromeUse:
    """The reader's way into the person's Chrome through the program `chrome-use`.

    `chrome-use` is a third party's program that works in the browser a person is signed in
    with, through an extension the person adds to Chrome. JobOS ships nothing of it. Each
    step here is one start of the program, which prints its answer as JSON; a background
    process of the tool keeps the connection to the browser between two starts.

    - One job has one session of the tool, and one caller at a time: whatever makes a
      caller for a job holds the job's lease. The tool gives a session a tab group of its
      own where the session runs from a directory of its own outside any Git repository,
      so the starts run from a directory under the client's state directory.
    - Every tab is asked for as a new tab, a caller's first too. Asked to open an address,
      the tool answers with a tab of the session that shows the address already, or loads
      it into the tab the session is on. Before its first tab a caller ends the session,
      which closes the tabs that an earlier caller for the job left and begins nothing
      where there is nothing. So no tab is taken over, and none is left behind with every
      start of the client.
    - Where Chrome cannot load the address of a new tab, the step fails and the tool keeps
      the tab, on Chrome's page for the error. Beside a tab that the caller holds, `tabs`
      has it with that address, to be loaded again or closed. A first tab goes with the
      next `open`, or with `end`.
    - A list of tabs asked of a session that has not begun would begin it, and the tool
      then opens a tab by itself, so before the first tab this caller has no tabs and asks
      for no list.
    - A tab is known by the browser's own identifier of it, which a `Tab` holds. The tool's
      name for a tab (`t2`) is its background process's: a process that begins while the
      session has tabs names them anew from `t1`, in an order of its own, so that a name
      can come to mean another tab. A process is new whenever the one before it has ended,
      by itself or not. So the tool's list of every tab is asked before each step, and the
      step is made under the name that the session's own row with the tab's identifier
      has then.
    - Where the tool has a record of the session and no process for it, it refuses that
      list and begins no process. Where the process is older than the browser, because
      Chrome was closed and started again, it fails at that list and does not connect
      anew. The session's own list begins a process or connects it, and makes no tab where
      the session still has tabs, so it is asked once, and then the list of every tab
      again.
    - A step is made only in a tab that the list shows as the session's own. The tool
      refuses a tab of another session, and a tab of the person's own, unless it is forced,
      which is never done here. The tab group decides nothing: it is how the tool shows
      the reader's tabs together, a tab of the person's that stands in it is not the
      session's, and a tab of the session's outside it still is.
    - Where no row of the session's has a tab's identifier, no step is made. A tab that
      the session's own list still has then is one that the person closed. It is told as
      `closed`, and the tool is asked to close it too, which takes it off that list. The
      tool waits about six seconds for the tab first, and that is waited for here, once;
      left on the list, the tab would hold up the end of the session for as long.
      Anything else is told as `replaced`, and the caller lists its tabs anew and finds its
      page by the address. A tab that the browser unloads is such a tab, because it gets
      another identifier.
    - A step in an unloaded tab loads its page again, but for a frame and a click, which
      are refused as `unloaded`, also once the page is loaded again. The tab has no size
      then before somebody looks at it. It draws nothing, and the tool would give up each
      frame after its 25 seconds. A click takes nearly as long, hits the page and not the
      element, and is told as made. A new tab for the address is like any other.
    - Nothing is asked while the tool's connection to the browser does not accept. Without
      it the tool can open a page of its own through the system, which starts a browser, and
      JobOS never starts one.
    - A frame, a click and a key wait until the hidden tab has drawn. `redraw` makes a still
      window draw meanwhile, where that is known to work. Before a frame the page is also
      given something to draw (`CHANGE`), and the tool is waited for until it gives the
      frame up itself: its session answers nothing else until then, so a caller that went
      on sooner would wait in its next step.
    - A right click is the right button pressed and released, in two starts of the tool.
      Once the press was asked for, the release is asked for whatever came of the press, so
      that no page is left with a button held down.
    """

    def __init__(self, job: str, program: str | os.PathLike | None = None, *,
                 dirs: paths.Dirs | None = None, home: Path | str | None = None,
                 env: Mapping[str, str] | None = None, platform: str | None = None,
                 redraw: Redraw | None = None):
        """`job` names the session. `program` is the path of `chrome-use` where it is not
        to be looked for. The other arguments stand for this computer's own in tests."""
        self.deadline: float | None = None
        self.session = session_name(job)
        self.directory = (paths.dirs() if dirs is None else dirs).state / "reader" / self.session
        self._given = program
        self._home = Path.home() if home is None else Path(home)
        self._env = os.environ if env is None else env
        self._platform = sys.platform if platform is None else platform
        self._redraw = Redraw() if redraw is None else redraw
        self.frames = new_frames(self._redraw.word)
        self._command: list[str] | None = None
        self._version: tuple[int, ...] | None = None
        self._begun = False
        self._names: dict[str, str] = {}        # the tool's name of each tab at the last list
        self._unloaded: set[str] = set()        # the tabs that a list showed as unloaded

    def tabs(self) -> list[Tab]:
        """The session's tabs as the browser has them now, each with the identifier, the
        address and the title that it has there. A tab that the person has closed is not
        among them, and one that the browser has unloaded is not `loaded`."""
        self._in_time("list the tabs")
        if not self._begun:
            return []
        rows = self._mine()
        if not rows:
            self._forget()      # a session without a tab is begun anew by the next tab
        return [Tab(row["targetId"], _text(row.get("url")), _text(row.get("title")),
                    row.get("discarded") is not True) for row in rows]

    def open(self, url: str) -> Tab:
        self._in_time("open a tab")
        check_address(url)
        first = not self._begun
        if first:
            # This costs the first tab some seconds: release 1.7.4 of the tool takes about
            # five to open a tab at once after `close`, and half a second otherwise.
            self._ask(["close"], 40, "close the tabs that an earlier run left")
        said = self._ask(["tab", "new", url], 60, "open a tab")
        ref, target = said.get("tabId"), said.get("targetId")
        if not (isinstance(ref, str) and _REF.fullmatch(ref)
                and isinstance(target, str) and _TARGET.fullmatch(target)):
            raise BrowserError("failed", "The browser tool opened a tab and did not say "
                                         "which of the session's tabs it is.")
        self._begun = True
        self._names[target] = ref
        if first:
            self._name_group()
        return Tab(target, _text(said.get("url")), _text(said.get("title")), True)

    def close(self, tab: Tab) -> None:
        self._own(tab, "close a tab")
        said, error = {}, None
        try:
            said = self._ask(["tab", "close"], 30, "close a tab", tab=tab)
        except BrowserError as raised:
            error = raised
        if error is not None:
            # Once the tool has closed a tab it goes on to another of the session's. Where
            # that is one the person has closed, it says after some seconds that the step
            # failed. So the list tells whether this tab is closed.
            with contextlib.suppress(BrowserError):
                self._mine()
            if tab.id in self._names:
                raise error
        self._names.pop(tab.id, None)
        if said.get("sessionClosed") is True or not self._names:
            self._forget()      # the tool ends a session with its last tab

    def load(self, tab: Tab, url: str) -> None:
        self._own(tab, "load a page")
        check_address(url)
        self._ask(["open", url], 45, "load a page", tab=tab)

    def evaluate(self, tab: Tab, script: str, argument: Any = None,
                 seconds: float = 10.0) -> Any:
        """Run `script` in the page of `tab` with `argument`, and return what it returns.

        The tool itself ends a script after eight seconds, so a larger `seconds` gains
        nothing. A smaller one ends this caller's wait and not the script: the tool's
        session answers nothing else until the script has ended or the eight seconds are
        over, and the next step in any tab of the job waits for that.
        """
        text = source(script, argument)
        self._own(tab, SCRIPT)
        return self._script(tab, text, seconds)

    def _script(self, tab: Tab, text: str, seconds: float) -> Any:
        """What the script in `text` returns in `tab`, which `_own` has found."""
        answer = _parsed(self._ask(["eval", "--stdin"], seconds, SCRIPT, text,
                                   tab=tab).get("result"))
        if isinstance(answer, dict) and answer.get("ok") is True:
            return whole(answer.get("value"))
        if isinstance(answer, dict) and answer.get("ok") is False:
            raise script_error(answer.get("kind"))
        raise BrowserError("failed", "The browser tool was asked to run a script and gave "
                                     "something else than the script's answer.")

    def frame(self, tab: Tab, seconds: float = 25.0) -> float:
        """Have `tab` draw a frame, and return how many seconds the frame took.

        The tool gives up a frame that does not come after `FRAME` seconds, and it cannot be
        told to do so sooner, so it is waited for: a smaller `seconds` changes nothing. Only
        the deadline of the pass ends the wait before that, and the next step then waits
        until the tool has given the frame up.
        """
        self._sized(tab, "draw a frame")
        # What comes of the script decides nothing. A page that draws by itself needs none,
        # and what keeps the tool from the page is told by the picture.
        with contextlib.suppress(BrowserError):
            self._script(tab, source(CHANGE), 10)
        # The tool draws a frame for a picture of the tab. The picture shows what the page
        # shows, so it is written under the reader's own directory and thrown away. One
        # that an earlier frame could not throw away goes first, and what cannot be removed
        # now either is left.
        for left in _left(self.directory):
            shutil.rmtree(left, ignore_errors=True)
        folder = _made(lambda: tempfile.mkdtemp(prefix="frame-", dir=self.directory),
                       f"A directory for a frame's picture in {self.directory}")
        limit = max(seconds, FRAME) + BEYOND
        began, error = time.monotonic(), None
        try:
            with self._waited():
                self._ask(["screenshot", os.path.join(folder, "frame.jpg")], limit,
                          "draw a frame", tab=tab,
                          cut=f"The tab drew no frame within {limit:g} seconds.")
        except BrowserError as raised:
            error = raised
        finally:
            shutil.rmtree(folder, ignore_errors=True)
        took = time.monotonic() - began
        if error is None or error.code == "deadline":
            count_frame(self.frames, took)
        if error is not None:
            raise error
        return took

    def click(self, tab: Tab, selector: str, right: bool = False) -> None:
        self._in_time("click")
        if not isinstance(selector, str) or not selector.strip() or selector.lstrip()[0] == "-":
            raise BrowserError("failed", "A click needs a selector, and one that begins with "
                                         "a hyphen would be read as an option of the tool.")
        self._sized(tab, "click")
        with self._waited():
            if not right:
                self._ask(["click", selector], 60, "click", tab=tab)
                return
            # The tool clicks with the left button only. A right click is the pointer moved
            # to the element's center, and the right button pressed and released there.
            # The tool's own click refuses a selector that several elements match. Its
            # answer for an element's box is the box of the first of them, so the elements
            # are counted before it is asked, and several are refused in the same words.
            count = self._script(tab, source(MATCHES, selector), 30)
            if isinstance(count, int) and count > 1:
                raise BrowserError(*fault("click", "", "selector_ambiguous"))
            place = _center(self._ask(["get", "box", selector], 30, "click", tab=tab))
            if place is None:
                raise BrowserError("failed", "The element to click has no place on the page.")
            self._ask(["mouse", "move", *place], 30, "click", tab=tab)
            try:
                self._ask(["mouse", "down", "right"], 30, "click", tab=tab)
            except BaseException:
                # Whatever ended the press, the page may have the button down. The release
                # is asked for all the same, and what ended the press stays the click's error.
                with contextlib.suppress(BrowserError):
                    self._release(tab)
                raise
            self._release(tab)

    def _release(self, tab: Tab) -> None:
        """Ask for the right button to be released in `tab`.

        This is the one step that the deadline of the pass does not end. It has five
        seconds of its own, also when the deadline has passed.
        """
        deadline, self.deadline = self.deadline, None
        try:
            self._ask(["mouse", "up", "right"], 5, "click", tab=tab)
        finally:
            self.deadline = deadline

    def key(self, tab: Tab, key: str) -> None:
        """Press `key`, named as a page reads it in a key's event (`Escape`, `Enter`,
        `ArrowDown`), or several joined by `+` (`Control+a`)."""
        self._in_time("press a key")
        if not isinstance(key, str) or not _KEY.fullmatch(key):
            raise BrowserError("failed", "A key is named by letters and digits, and keys "
                                         "that are pressed together are joined by a plus sign.")
        self._own(tab, "press a key")
        with self._waited():
            self._ask(["press", key], 30, "press a key", tab=tab)

    def end(self) -> None:
        self._in_time("end its session")
        try:
            self._ask(["close"], 40, "end its session")
        finally:
            self._forget()      # whatever came of it, the next tab begins a session

    def describe(self) -> dict:
        """What a check of this computer finds: the program, its version, whether the
        browser is connected, the session's name and what the redraw of a still window can
        do here. `error` and `message` name the first thing that keeps the reader from
        working, or are empty. Nothing is asked of the browser and no session is begun.
        """
        found = {"program": None, "version": None, "minimum": _dotted(MINIMUM),
                 "connected": accepts(self._home), "session": self.session,
                 "redraw": self._redraw.look(), "error": "", "message": ""}
        self.frames["redraw"] = found["redraw"]
        problem = None
        command = program(self._given, self._env, self._platform, self._home)
        if command is None:
            problem = _not_installed()
        # Where Windows blocks the program, there is never a connection, and every start
        # of the program shows the person a message. So there it is started only once the
        # browser is connected.
        elif found["connected"] or self._platform != "win32":
            found["program"] = " ".join(command)
            try:
                version = self._said_version(command, 20)
            except BrowserError as error:
                problem = error
            else:
                found["version"] = _dotted(version)
                if version < MINIMUM:
                    problem = _too_old(version)
        else:
            found["program"] = " ".join(command)
        if problem is None and not found["connected"]:
            problem = BrowserError("not_connected", CLOSED)
        if problem is not None:
            found["error"], found["message"] = problem.code, problem.message
        return found

    def _in_time(self, doing: str) -> float | None:
        """The seconds that are left of the pass, or None where it has no deadline."""
        if self.deadline is None:
            return None
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise out_of_time(doing)
        return left

    def _own(self, tab: Tab, doing: str) -> None:
        """Make sure of `tab` before a step in it: the tool's list of every tab has it as one
        of the session's own. The steps that follow are asked under its name in that list."""
        self._in_time(doing)
        held = getattr(tab, "id", None)
        if not isinstance(held, str) or not _TARGET.fullmatch(held):
            raise refusal()
        if not self._begun:
            raise replaced()        # the session that had the tab is gone, and it with it
        self._mine()
        if held not in self._names:
            raise self._missing(held)

    def _sized(self, tab: Tab, doing: str) -> None:
        """The same before a step that needs a tab whose view has a size."""
        self._own(tab, doing)
        if tab.id in self._unloaded:
            raise unloaded()

    def _missing(self, held: str) -> BrowserError:
        """The error for a tab with the identifier `held`, which none of the session's own
        rows in the list of every tab has.

        The session's own list keeps a tab that the person has closed. Such a tab is closed
        for the tool as well, under the name that the list has just given it, and whatever
        comes of that, the tab is told as closed.
        """
        listed = self._ask(["tab", "list", "--full"], 30, "list the tabs").get("tabs")
        names = [row.get("tabId") for row in listed if isinstance(row, dict)
                 and row.get("targetId") == held] if isinstance(listed, list) else []
        error = replaced()
        if names and isinstance(names[0], str) and _REF.fullmatch(names[0]):
            error = closed()
            with contextlib.suppress(BrowserError):
                self._ask(["tab", "close", names[0]], 30, "close a tab")
        if not self._names:
            self._forget()      # a session without a tab is begun anew by the next tab
        return error

    def _mine(self) -> list[dict]:
        """The session's own tabs in the tool's list of every tab of the browser, which
        touches none of them. Each row has the tool's name for the tab at this moment and
        the browser's identifier of it, and the names are noted for the steps that follow.

        Where the tool fails because the session has no background process, or has one that
        lost the browser, the session's own list is asked once, which begins or connects
        one, and then this list again.
        """
        words = ["tab", "list", "--all", "--limit", "500"]
        answer, problem = self._once(words, 30, "list the tabs")
        if problem is not None and (NO_PROCESS in problem[2] or NO_ANSWER in problem[2]):
            self._ask(["tab", "list", "--full"], 30, "list the tabs")
            answer, problem = self._once(words, 30, "list the tabs")
        if problem is not None:
            raise BrowserError(problem[0], problem[1])
        rows = answer.get("browserTabs")
        mine = [row for row in rows if _is_own(row)] if isinstance(rows, list) else []
        self._names = {row["targetId"]: row["tabId"] for row in mine}
        self._unloaded.update(row["targetId"] for row in mine if row.get("discarded") is True)
        return mine

    def _name_group(self) -> None:
        try:
            self._ask(["session", "name", GROUP], 20, "name its tab group")
        except BrowserError:
            pass        # the group then keeps the title the tool gave it

    def _forget(self) -> None:
        self._begun, self._names, self._unloaded = False, {}, set()

    @contextlib.contextmanager
    def _waited(self) -> Iterator[None]:
        """Around a step that waits for the hidden tab to draw."""
        try:
            with self._redraw.during():
                yield
        finally:
            self.frames["redraws"], self.frames["redraw"] = self._redraw.count, self._redraw.word

    def _ask(self, words: list[str], seconds: float, doing: str, script: str | None = None,
             cut: str | None = None, tab: Tab | None = None) -> dict:
        """Ask the tool for one step and return what it answered.

        `script` goes to its standard input. `cut` is the sentence for a step that took
        longer than its `seconds`. With `tab` the step is one in that tab, which `_own` has
        found for it.
        """
        answer, problem = self._once(self._words(words, tab), seconds, doing, script, cut)
        if problem is not None:
            raise BrowserError(problem[0], problem[1])
        return answer

    def _words(self, words: list[str], tab: Tab | None) -> list[str]:
        """The command `words` with the tool's name for `tab` where the tool takes it:
        behind `tab close`, and in front of every other command."""
        if tab is None:
            return words
        name = self._names[tab.id]
        return [*words, name] if words == ["tab", "close"] else ["--tab", name, *words]

    def _once(self, words: list[str], seconds: float, doing: str, script: str | None = None,
              cut: str | None = None) -> tuple[dict, tuple[str, str, str] | None]:
        """One start of the tool for a step: its answer, or the reason code and the sentence
        for a step it refused, with the tool's own words for the refusal where it gave any."""
        self._in_time(doing)
        command = self._ready(doing)
        left = self._in_time(doing)
        # `--json` goes first: after a `--` the tool takes every word for text to type.
        done = self._run(command + ["--json"] + words,
                         seconds if left is None else min(seconds, left), script)
        if done is None and left is not None and left <= seconds:
            raise out_of_time(doing)
        if done is None:
            raise BrowserError("deadline", cut or f"The browser took longer than {seconds:g} "
                                                  f"seconds to {doing}.")
        status, printed, complained = done
        answer = _answer(printed)
        if answer is None:
            said = mask(complained.strip() or printed.strip())[-300:]
            if _NOT_CONNECTED.search(said):
                return {}, ("not_connected", CLOSED, "")
            # What stands where an answer should can be a page's text, whatever went wrong.
            # So it is counted and not repeated.
            return {}, ("failed", f"The browser tool gave no answer when it was asked to "
                                  f"{doing} (characters it printed instead: "
                                  f"{len(printed) + len(complained)}).", "")
        if answer.get("success") is False or answer.get("ok") is False or status != 0:
            error = answer.get("error")
            said = error if isinstance(error, str) else json.dumps(error)
            code = answer.get("code") or (error.get("code") if isinstance(error, dict) else "")
            return {}, (*fault(doing, said, code if isinstance(code, str) else ""), said)
        data = answer.get("data", answer)
        return data if isinstance(data, dict) else {}, None

    def _ready(self, doing: str) -> list[str]:
        """The tool's command, once the tool is there, the browser is connected and the
        tool is new enough. Its version is asked once."""
        if self._command is None:
            self._command = program(self._given, self._env, self._platform, self._home)
        if self._command is None:
            raise _not_installed()
        if not accepts(self._home):
            raise BrowserError("not_connected", CLOSED)
        if self._version is None:
            left = self._in_time(doing)
            version = self._said_version(self._command, 20 if left is None else min(20, left))
            if version < MINIMUM:
                raise _too_old(version)
            self._version = version
        return self._command

    def _said_version(self, command: list[str], seconds: float) -> tuple[int, ...]:
        done = self._run(command + ["--version"], seconds, None, session=False)
        version = version_of(done[1]) if done is not None and done[0] == 0 else None
        if version is None:
            raise BrowserError("failed", f"The program {command[0]} did not say which "
                                         "version of chrome-use it is.")
        return version

    def _run(self, argv: list[str], seconds: float, script: str | None,
             session: bool = True) -> tuple[int, str, str] | None:
        """Start the program once, in its closed environment and from the session's own
        directory. Returns how it ended and what it printed, or None where it was ended
        because it took longer than `seconds`: no process is left behind then."""
        self._directory()
        options = dict(quiet(), cwd=str(self.directory), capture_output=True, timeout=seconds,
                       env=environment(self.session if session else None, self._home,
                                       self._env, self._platform))
        if script is None:
            options["stdin"] = subprocess.DEVNULL
        else:
            options["input"] = script.encode("utf-8")
        reason = None
        try:
            done = subprocess.run(argv, **options)
        except subprocess.TimeoutExpired:
            return None
        except OSError as error:
            reason = error.strerror or type(error).__name__
        if reason is not None:
            raise BrowserError("failed", f"The program {argv[0]} could not be started: {reason}.")
        return (done.returncode, done.stdout.decode("utf-8", "replace"),
                done.stderr.decode("utf-8", "replace"))

    def _directory(self) -> None:
        """Make sure of the session's directory, for the person alone."""
        _made(lambda: files.private_dir(self.directory),
              f"The reader's directory {self.directory}")


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def _dotted(version: tuple[int, ...]) -> str:
    return ".".join(str(part) for part in version)


def _not_installed() -> BrowserError:
    return BrowserError("not_installed", "The program chrome-use was not found on this "
                                         f"computer. It is installed from {PAGE}, together "
                                         "with its extension for Chrome.")


def _too_old(version: tuple[int, ...]) -> BrowserError:
    return BrowserError("too_old", f"The chrome-use on this computer is version "
                                   f"{_dotted(version)}, and the reader needs "
                                   f"{_dotted(MINIMUM)} or newer. A newer one is installed "
                                   f"from {PAGE}.")
