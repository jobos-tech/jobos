"""How what JobOS prints stands in a terminal: in rows that end between two words.

A terminal goes on in a new row wherever a line reaches its edge, in the middle of a word too, and
most sentences of JobOS are longer than a terminal is wide. `jobos.cli` puts the standard output
and the standard error of every command behind `between_words`, so a command prints its sentences as
they are, with whatever it prints them.
"""

from __future__ import annotations

import contextlib
import os
import re
import shutil
import threading
import unicodedata
from typing import Iterator, TextIO

_TO_THE_END = r"(?:[^),:.]|[:.](?! ))*"
"""The rest of a command: up to a comma, to a parenthesis or to the end of its sentence."""

_WHOLE = "|".join((
    r"`[^`]*`",
    r"(?:(?<=: )|^)(?:[A-Z_]+=[^ ]+ |\$env:[^;]*; )*(?:jobos|hermes|uv tool) " + _TO_THE_END,
    r"(?<![^ ])[^ ]+ -m pip " + _TO_THE_END,
    r"(?:sudo apt update; )?(?:sudo apt|brew|winget) install " + _TO_THE_END,
    # A blank is inside a path where one of the next words has a separator in it.
    r"(?<![^ \"'(=])(?:/|[A-Z]:\\)[^ ]*(?: (?:[^ /\\:;,()]+ ){0,2}[^ /\\:;,()]+[/\\][^ ]*)*",
    r"^\w+ = .*"))
"""What a person copies from a line, and what is therefore printed in one row: what stands between
backticks, a command that is named without them after a colon or in a line of its own, one that
installs something, a path, and a line of a settings file."""

_PARTS = re.compile(rf"(?:{_WHOLE}|[^ ])+| +")
"""A stretch of a line at whose blanks no row may end, or the blanks between two of them."""

_UNSEEN = re.compile(r"\x1b\[[0-?]*[ -/]*[@-~]")
"""What sets a color in a terminal and takes no column there."""


def width(text: str) -> int:
    """How many columns a terminal gives `text`. A tab counts as the most that it can take."""
    return sum(8 if sign == "\t" else 2 if unicodedata.east_asian_width(sign) in ("W", "F") else
               unicodedata.category(sign) not in ("Mn", "Me", "Cf", "Cc")
               for sign in _UNSEEN.sub("", text))


def broken(text: str, room: int, row: str = "") -> str:
    """`text` with a line feed in the place of the blanks at which a row of `room` columns ends.
    `row` is what stands in the terminal's row already, to the left of it.

    What is to be copied (`_WHOLE`) is not broken, and neither is a word, however long. A line that
    begins with two blanks belongs to a table and stays as it is. So does one that has gone back to
    the start of its row and does not end here: that is a progress line, which the next one
    replaces."""
    lines = text.split("\n")
    for number, line in enumerate(lines):
        before, back, line = line.rpartition("\r")
        if not back or number < len(lines) - 1:
            line = _line(line, room, "" if back or number else row)
        lines[number] = before + back + line
    return "\n".join(lines)


def _line(line: str, room: int, row: str) -> str:
    if (row + line).startswith("  "):
        return line
    said, gap, used = "", "", width(row)
    for part in _PARTS.findall(line):
        if part.startswith(" "):
            gap = part
            continue
        takes = width(gap + part)
        if used and (gap or row.endswith(" ")) and used + takes > room:
            said, used = f"{said}\n{part}", width(part)
        else:
            said, used = said + gap + part, used + takes
        gap = row = ""
    return said + gap


@contextlib.contextmanager
def between_words(stream: TextIO) -> Iterator[None]:
    """Have what is written to `stream` broken between words (`broken`) where it is a terminal. Any
    other stream gets every byte as before.

    A line can come in pieces. Python shows a terminal nothing of one before its end, before a
    carriage return or before `flush`, and until then it is held back here as well. The terminal is
    asked for its width at each line, because a person can change it."""
    if not _is_terminal(stream):
        yield
        return
    write, flush, lock = stream.write, stream.flush, threading.RLock()
    held = row = ""

    def show(text: str) -> None:
        nonlocal row
        text = broken(text, _columns(stream) - 1, row)
        row = re.split("[\r\n]", row + text)[-1]
        write(text)

    def put(text: str) -> int:
        nonlocal held
        with lock:
            held += text
            ends = len(held) if "\r" in held else held.rfind("\n") + 1
            if ends:
                ready, held = held[:ends], held[ends:]
                show(ready)
        return len(text)

    def put_out() -> None:
        nonlocal held
        with lock:
            if held:
                ready, held = held, ""
                show(ready)
            flush()

    stream.write, stream.flush = put, put_out
    try:
        yield
    finally:
        # Python writes out its streams once more when it ends, and says there what went wrong.
        with contextlib.suppress(OSError, ValueError):
            put_out()
        as_printed(stream)


def as_printed(stream: TextIO) -> None:
    """Have what is written to `stream` from now on stay as it is, in a terminal too."""
    for name in ("write", "flush"):
        getattr(stream, "__dict__", {}).pop(name, None)


def _is_terminal(stream: TextIO) -> bool:
    try:
        return stream.isatty()
    except ValueError:          # it is closed
        return False


def _columns(stream: TextIO) -> int:
    """How many columns the terminal has now. `shutil` asks that of the standard output alone, which
    can lead into a file while the errors stand in the terminal. One that does not know its width
    counts as one of 80 columns."""
    own = 0
    with contextlib.suppress(OSError, ValueError):
        own = os.get_terminal_size(stream.fileno()).columns
    return shutil.get_terminal_size((own or 80, 24)).columns
