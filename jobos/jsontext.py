"""One entry in a JSON file that belongs to another program.

An agent without a command for its settings keeps the programs that it starts in a JSON file, each
under its name in one object of the file. The file is the person's: they wrote it, or another
program did, and it can hold keys and layout that JobOS knows nothing of. So the file is not read,
changed as a value and written anew. `put` and `drop` change its text at the one place that is
meant, and every other character stays, with the indentation, the ends of the lines and the way in
which a number is written.

Only strict JSON is taken. A file with comments, one that is cut off, and one in which a name that
matters stands twice are refused with `Unexpected`, because nobody can tell here how the program
that owns the file reads them.
"""

from __future__ import annotations

import json
import re
from typing import Any, NamedTuple

_BLANKS = re.compile(r"[ \t\r\n]*")

_DECODER = json.JSONDecoder()


class Unexpected(ValueError):
    """The text is not what it should be. The error's own text says what it is instead, as the end
    of a sentence whose beginning names the file."""


class _Member(NamedTuple):
    name: str
    start: int
    """Where its name begins."""
    value: int
    """Where its value begins."""
    end: int
    """The place behind its value."""


class _Object(NamedTuple):
    start: int
    """Where its brace stands."""
    members: list[_Member]
    end: int
    """Where its closing brace stands."""


def members(text: str, outer: str) -> dict[str, Any]:
    """What the object called `outer` holds. Nothing where the text is empty or has none."""
    found = _checked(text).get(outer, {}) if text.strip() else {}
    if not isinstance(found, dict):
        raise _no_object(outer)
    return found


def put(text: str, outer: str, name: str, value: Any) -> str:
    """`text` with `value` as the member `name` of the object called `outer`. One that is there is
    replaced in its place, and a new one goes behind the others. An object that is missing is made,
    and an empty text becomes a whole file."""
    if not text.strip():
        return put("{}\n", outer, name, value)
    root, entries = _find(text, outer)
    if entries is None:
        return _insert(text, root, outer, {name: value})
    there = _member(entries, name)
    if there is None:
        return _insert(text, entries, name, value)
    return (text[:there.value] + _written(text, value, _blanks(text, there.start))
            + text[there.end:])


def drop(text: str, outer: str, name: str) -> str:
    """`text` without the member `name` of the object called `outer`, and as it is where there is
    none."""
    if not text.strip():
        return text
    _, entries = _find(text, outer)
    there = entries and _member(entries, name)
    if not there:
        return text
    at = entries.members.index(there)
    if len(entries.members) == 1:
        begin, end = entries.start + 1, entries.end
    elif at:
        begin, end = entries.members[at - 1].end, there.end
    else:
        begin, end = there.start, entries.members[1].start
    return text[:begin] + text[end:]


def _checked(text: str) -> dict[str, Any]:
    try:
        found = json.loads(text)
    except json.JSONDecodeError as error:
        raise Unexpected(f"it is not JSON (line {error.lineno}, column {error.colno})") from None
    except RecursionError:
        raise Unexpected("it is nested too deeply") from None
    if not isinstance(found, dict):
        raise Unexpected("it does not hold an object")
    return found


def _find(text: str, outer: str) -> tuple[_Object, _Object | None]:
    """The object that is the whole of `text`, and the one called `outer` in it."""
    _checked(text)
    root = _object(text, _BLANKS.match(text).end())
    there = _member(root, outer)
    if there is None:
        return root, None
    if text[there.value] != "{":
        raise _no_object(outer)
    return root, _object(text, there.value)


def _object(text: str, start: int) -> _Object:
    """The object whose brace stands at `start`, in a text that is known to be JSON."""
    found, at = [], _BLANKS.match(text, start + 1).end()
    while text[at] != "}":
        name, end = _DECODER.raw_decode(text, at)
        colon = _BLANKS.match(text, end).end()
        value = _BLANKS.match(text, colon + 1).end()
        _, behind = _DECODER.raw_decode(text, value)
        found.append(_Member(name, at, value, behind))
        at = _BLANKS.match(text, behind).end()
        if text[at] == ",":
            at = _BLANKS.match(text, at + 1).end()
    return _Object(start, found, at)


def _member(of: _Object, name: str) -> _Member | None:
    found = [member for member in of.members if member.name == name]
    if len(found) > 1:
        raise Unexpected(f"it has `{name}` twice")
    return found[0] if found else None


def _insert(text: str, into: _Object, name: str, value: Any) -> str:
    """`text` with a new member at the end of the object `into`."""
    if into.members:
        last = into.members[-1]
        gap, close = _blanks(text, last.start), ""
        if "\n" not in gap and len(into.members) == 1:
            # On one line no blank stands in front of a first member. The one behind its colon
            # tells whether the file has any.
            gap = _blanks(text, last.value)
        before, behind = text[:last.end] + ",", text[last.end:]
    else:
        gap, close = _opened(text, into)
        before, behind = text[:into.start + 1], text[into.end:]
    key = json.dumps(name, ensure_ascii=False)
    return f"{before}{gap}{key}: {_written(text, value, gap)}{close}{behind}"


def _opened(text: str, empty: _Object) -> tuple[str, str]:
    """The blanks that go in front of the first member of an object that has none, and those in
    front of its closing brace. It opens over several lines, as the programs lay it out that write
    such files, unless it stands in a file that is all on one line."""
    if text[:empty.start].strip() and "\n" not in text.strip():
        return "", ""
    line = text[text.rfind("\n", 0, empty.start) + 1:empty.start]
    close = ("\r\n" if "\r\n" in text else "\n") + line[:len(line) - len(line.lstrip())]
    return close + _unit(text), close


def _blanks(text: str, end: int) -> str:
    """The blanks that stand in front of the place `end`."""
    begin = end
    while text[begin - 1] in " \t\r\n":
        begin -= 1
    return text[begin:end]


def _unit(text: str) -> str:
    """By how much the file indents one level: the indentation of the first member of all."""
    root = _object(text, _BLANKS.match(text).end())
    gap = _blanks(text, root.members[0].start) if root.members else ""
    return gap.rpartition("\n")[2] if "\n" in gap else "  "


def _written(text: str, value: Any, gap: str) -> str:
    """`value` as a member of an object in `text` whose members have the blanks `gap` in front of
    them: on one line where they are, and otherwise over several, each as deep as it belongs."""
    if "\n" not in gap:
        return json.dumps(value, ensure_ascii=False)
    depth = gap.rpartition("\n")[2]
    end = "\r\n" if gap.endswith(f"\r\n{depth}") else "\n"
    # JSON writes the end of a line within a word as an escape, so each one here is of the layout.
    return json.dumps(value, ensure_ascii=False, indent=_unit(text)).replace("\n", end + depth)


def _no_object(outer: str) -> Unexpected:
    return Unexpected(f"`{outer}` in it is not an object")
