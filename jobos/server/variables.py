"""The environment variables of a job: the passwords, keys, addresses and settings that the job's
tools read, for each environment of the job, such as `dev` and `prod`.

The rules for a name, an environment, a value and a description stand here. Each function gives the
sentence with which something is refused, without its capital and its period, or None for what is
taken. A sentence names the variable and the rule and never holds any of a value.
"""

from __future__ import annotations

import json
import re
from typing import Any

VALUE_BYTES = 12 * 1024
"""How many bytes a value has at the most, in UTF-8."""

DESCRIPTION_LIMIT = 500
"""How many characters a description has at the most."""

# Letters and digits of ASCII alone: every system takes a name of them, and `\w` would let through
# those of every script.
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}")
_ENVIRONMENT = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")

# Half of a surrogate pair, as JSON can spell it. It is no character, and neither UTF-8 nor the file
# of the records can hold it.
_HALF = re.compile("[\ud800-\udfff]")


def bad_name(name: Any) -> str | None:
    """Why no variable can have this name."""
    if isinstance(name, str) and _NAME.fullmatch(name):
        return None
    return (f"{_shown(name)} is no name for a variable: it takes letters, digits and underscores, "
            "128 at the most, and no digit in front")


def bad_environment(name: Any) -> str | None:
    """Why no environment can have this name."""
    if isinstance(name, str) and _ENVIRONMENT.fullmatch(name):
        return None
    return (f"{_shown(name)} is no name for an environment: it takes lower-case letters, digits "
            "and hyphens, 32 at the most, and no hyphen in front")


def bad_value(name: str, value: Any) -> str | None:
    """Why the variable `name` cannot have this value. Any text will do that an environment of a
    program can hold, and an empty one too."""
    if not isinstance(value, str):
        return f"the value of {name} is no text"
    if "\0" in value:
        return f"the value of {name} holds a NUL character, which no environment can hold"
    if _HALF.search(value):
        return f"the value of {name} holds half of a surrogate pair, which is no text"
    size = len(value.encode("utf-8"))
    if size > VALUE_BYTES:
        return f"the value of {name} has {size:,} bytes, and {VALUE_BYTES:,} are the most"
    return None


def bad_description(text: Any) -> str | None:
    """Why no variable can have this description."""
    if (isinstance(text, str) and len(text) <= DESCRIPTION_LIMIT
            and text.splitlines() in ([], [text]) and not _HALF.search(text)):
        return None
    return f"a description is one line of {DESCRIPTION_LIMIT} characters at the most"


def _shown(given: Any) -> str:
    """What was given for a name, as a sentence shows it: as it stands, or as JSON writes it where
    it is no text or could not be seen for what it is, as a blank, a line break or nothing."""
    if isinstance(given, str) and re.fullmatch(r"\S+", given) and given.isprintable():
        return given
    return json.dumps(given)
