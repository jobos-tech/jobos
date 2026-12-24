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
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Protocol


class BrowserError(Exception):
    """The way into the browser failed. `code` is a reason code of the pass."""
    code: str       # not_installed, too_old, not_connected, busy, deadline, refused,
                    # script, failed
    message: str    # one sentence for a person; never a word of a page

    def __init__(self, code: str, message: str):
        self.code = code
        self.message = mask(message)
        super().__init__(self.code, self.message)

    def __str__(self) -> str:
        return self.message


@dataclass(frozen=True)
class Tab:
    id: str         # the tool's own name for the tab; nobody else reads it
    url: str
    title: str
    loaded: bool    # False for a tab the browser has unloaded to save memory


class Browser(Protocol):
    deadline: float | None      # a time.monotonic() value; every step ends there with
                                # BrowserError("deadline", ...). The pass sets it.
    frames: dict                # {"asked": int, "late": int, "worst": float,
                                #  "redraws": int, "redraw": str}

    def tabs(self) -> list[Tab]: ...             # the tabs of this session's group only
    def open(self, url: str) -> Tab: ...         # a new tab of the group, never shown
    def close(self, tab: Tab) -> None: ...
    def load(self, tab: Tab, url: str) -> None: ...   # http, https, about:blank only
    def evaluate(self, tab: Tab, script: str, argument: Any = None,
                 seconds: float = 10.0) -> Any: ...
    def frame(self, tab: Tab, seconds: float = 3.0) -> float: ...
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
    return BrowserError("refused", "The tab is not one of the reader's own: another program "
                                   "owns it, or it was taken out of the reader's tab group.")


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
