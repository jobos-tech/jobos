"""The environment variables of a job: the passwords, keys, addresses and settings that the job's
tools read, for each environment of the job, such as `dev` and `prod`.

`Variables` is the one place that knows the rules. A request and a command call it and check nothing
themselves, and what is refused is a `Refused` whose sentence both of them give.

Every job has the environment `default`, also when it is empty. Another one is there as long as it
has a variable. Who asks for an environment gets the variables of `default` and its own, and where
both have a name its own counts.

A value is kept exactly as it was given, and no earlier one is kept. So a change and a removal name
the revision of the variable that the person was shown: the number of the last line about it in the
record of changes (`jobos.server.changes`), which never comes twice. Each is one transaction with
its line there.

A value leaves here where that one value or an environment is asked for, and nowhere else. No list,
no sentence and no line of the record holds any of one. They name the variable and the rule.
"""

from __future__ import annotations

import json
import re
import sqlite3
from typing import Any

from jobos.server import changes
from jobos.server.refused import Refused

DEFAULT = "default"
"""The environment that every job has, and whose variables every other one of the job has too."""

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

TABLES = """
CREATE TABLE IF NOT EXISTS variables (
    job         TEXT NOT NULL REFERENCES jobs(slug),
    environment TEXT NOT NULL,
    name        TEXT NOT NULL,
    value       TEXT NOT NULL,
    description TEXT NOT NULL,
    changed_at  REAL NOT NULL,
    revision    INTEGER NOT NULL,       -- the number of the last line that was written about it
    PRIMARY KEY (job, environment, name)
);
"""


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


# The rules. Each function gives the sentence with which something is refused, without its capital
# and its period, or None for what is taken.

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


def _bad_revision(revision: Any) -> str | None:
    if isinstance(revision, int) and not isinstance(revision, bool):
        return None
    return ("revision is the whole number that the list gives for the variable, or 0 for one that "
            "is not there")


def _shown(given: Any) -> str:
    """What was given for a name, as a sentence shows it: as it stands, or as JSON writes it where
    it is no text or could not be seen for what it is, as a blank, a line break or nothing."""
    if isinstance(given, str) and re.fullmatch(r"\S+", given) and given.isprintable():
        return given
    return json.dumps(given)


def _allow(sentence: str | bool | None) -> None:
    """Refuse what broke a rule with the sentence of the rule, and let the rest pass."""
    if sentence:
        raise Refused(400, "bad_variable", sentence)


def _no_variable(job: str, environment: Any, name: Any) -> Refused:
    return Refused(404, "no_variable",
                   f"{job} has no variable {_shown(name)} in {_shown(environment)}")


def _changed_since(environment: str, name: str, present: int) -> Refused:
    return Refused(409, "changed_since", f"{environment}/{name} has another value by now than the "
                                         "one that you were shown", revision=present)


class Variables:
    """The variables of one server, asked for one job at a time. `store` is the server's records,
    whose one connection and lock everything here goes over. Whether a job exists is for the caller
    to know."""

    def __init__(self, store):
        self._store = store

    # Reading

    def listed(self, job: str) -> list[dict]:
        """The environments of the job, `default` first and the others by name, each as `{"name",
        "variables"}`. A variable is `{"name", "description", "changed_at", "revision", "empty"}`,
        and they are in the order of their names. Whether a value is empty is all that is said of
        it."""
        found: dict[str, list[dict]] = {DEFAULT: []}
        for row in self._store._all(
                "SELECT environment, name, description, changed_at, revision, value = '' AS empty "
                "FROM variables WHERE job = ? ORDER BY environment, name", (job,)):
            variable = {**dict(row), "empty": bool(row["empty"])}
            found.setdefault(variable.pop("environment"), []).append(variable)
        return [{"name": name, "variables": held} for name, held in found.items()]

    def value(self, job: str, environment: str, name: str) -> tuple[str, int]:
        """The value of exactly this variable, never that of `default` in its place, and its
        revision."""
        held = self._held(job, environment, name)
        if not held["revision"]:
            raise self._missing(job, environment, name)
        return held["value"], held["revision"]

    def asked(self, job: str, environment: str = DEFAULT) -> dict[str, str]:
        """The values that a tool gets which asks for this environment, by the names of their
        variables and in the order of these: those of `default`, and over them its own."""
        rows = [] if bad_environment(environment) else self._store._all(
            "SELECT environment, name, value FROM variables WHERE job = ? AND environment "
            "IN (?, ?) ORDER BY name, environment <> ?", (job, DEFAULT, environment, DEFAULT))
        if environment != DEFAULT and environment not in [row["environment"] for row in rows]:
            raise self._no_environment(job, environment)
        return {row["name"]: row["value"] for row in rows}

    def _held(self, job: str, environment: Any, name: Any) -> dict:
        """What the records have of a variable: its value, its description and its revision, which
        is 0 where there is none. Nothing can be there under a name that breaks its rule, and SQLite
        could not be asked for everything that a request can hold."""
        row = None if bad_environment(environment) or bad_name(name) else self._store._one(
            "SELECT value, description, revision FROM variables WHERE job = ? AND environment = ? "
            "AND name = ?", (job, environment, name))
        return dict(row) if row else {"value": None, "description": "", "revision": 0}

    def _missing(self, job: str, environment: Any, name: Any) -> Refused:
        """The refusal for a variable that is not there, or whose environment is not."""
        if environment in [held["name"] for held in self.listed(job)]:
            return _no_variable(job, environment, name)
        return self._no_environment(job, environment)

    def _no_environment(self, job: str, environment: Any) -> Refused:
        """The refusal for an environment that is not there. It names those that are, because
        `default` in the place of a name that was mistyped would hand a tool the values that were
        meant for another place."""
        *others, last = [held["name"] for held in self.listed(job)]
        there = f"{', '.join(others)} and {last}" if others else last
        return Refused(404, "no_environment",
                       f"{job} has no environment {_shown(environment)}; it has {there}")

    # Changing

    def set(self, job: str, environment: str, name: str, way: str, revision: int,
            value: str | None = None, description: str | None = None) -> str:
        """Add a variable or change it. What is None stays as it is. Returns "added", "changed", or
        "same" where nothing differs from what is there. That leaves no line, whatever `revision`
        says, so a change that is sent again because its answer was lost is made once.

        `revision` is that of the variable as the person was shown it, and 0 where there was none.
        Another one is refused with 409 `changed_since` and the present `revision`. `way` is the
        word for who asks (`jobos.server.changes`).
        """
        _allow(bad_name(name) or bad_environment(environment)
               or value is not None and bad_value(name, value)
               or description is not None and bad_description(description)
               or _bad_revision(revision))
        with self._store.transaction() as db:
            held = self._held(job, environment, name)
            outcome = self._outcome(job, environment, name, held, revision, value, description)
            if outcome != "same":
                self._write(db, job, environment, name, way, outcome,
                            held["value"] if value is None else value,
                            held["description"] if description is None else description)
        return outcome

    def remove(self, job: str, environment: str, name: str, way: str, revision: int) -> None:
        """Remove a variable, for good. `revision` and `way` are as for `set`. One that is not there
        is refused with 404 `no_variable`, also where its environment went with it, so that who asks
        again after a lost answer knows that it is gone."""
        _allow(_bad_revision(revision))
        with self._store.transaction() as db:
            held = self._held(job, environment, name)
            if not held["revision"]:
                raise _no_variable(job, environment, name)
            if revision != held["revision"]:
                raise _changed_since(environment, name, held["revision"])
            changes.made(db, self._store.clock(), way, "variable_removed", job,
                         f"{environment}/{name}")
            db.execute("DELETE FROM variables WHERE job = ? AND environment = ? AND name = ?",
                       (job, environment, name))

    def _outcome(self, job: str, environment: str, name: str, held: dict, revision: int,
                 value: str | None, description: str | None) -> str:
        """What comes of a change of the variable `held`, or why it is refused. It is asked in the
        transaction that writes, so that what it read still holds then."""
        there = held["revision"]
        if (there and value in (None, held["value"])
                and description in (None, held["description"])):
            return "same"
        if revision != there:
            raise _changed_since(environment, name, there)
        if there:
            return "changed"
        if value is None:
            raise self._missing(job, environment, name)
        other = self._store._one(
            "SELECT environment, name FROM variables WHERE job = ? AND name = ? COLLATE NOCASE "
            "AND name <> ? ORDER BY environment", (job, name, name))
        if other:
            _allow(f"{name} differs from {other['name']} in {other['environment']} by its capitals "
                   "alone, and Windows takes the two for one")
        return "added"

    def _write(self, db: sqlite3.Connection, job: str, environment: str, name: str, way: str,
               outcome: str, value: str, description: str) -> None:
        now = self._store.clock()
        revision = changes.made(db, now, way, f"variable_{outcome}", job, f"{environment}/{name}")
        db.execute("INSERT OR REPLACE INTO variables (job, environment, name, value, description, "
                   "changed_at, revision) VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (job, environment, name, value, description, now, revision))
