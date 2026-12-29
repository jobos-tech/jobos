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
its line there. A value that went is in no file of the records once their log was emptied, which
follows the change (`jobos.server.store.Store.settle`).

The values lie in the file of the records as they were written. Before one is written there, the
directory and the files of the records are closed to the other accounts of the computer. A value
leaves here where that one value or an environment is asked for, and those that are secret for what
leaves them out of the words on the screens and in the chats of the job (`Variables.secret`). No
list, no sentence and no line of the record holds any of one. They name the variable and the rule.

The variables of an environment can come from a file of lines `NAME=value` and be written as one.
`read` gives what such a file holds and `Variables.take` imports it, all or nothing. `written` gives
the text of a file.
"""

from __future__ import annotations

import contextlib
import errno
import json
import os
import re
import sqlite3
import stat
from pathlib import Path
from typing import Any

from jobos import files
from jobos.server import changes, scrub
from jobos.server.refused import Refused

DEFAULT = "default"
"""The environment that every job has, and whose variables every other one of the job has too."""

VALUE_BYTES = 12 * 1024
"""How many bytes a value has at the most, in UTF-8."""

DESCRIPTION_LIMIT = 500
"""How many characters a description has at the most."""

BODY_BYTES = 96 * 1024
"""How long a request that changes a variable may be. A value of control characters has six
characters of JSON for each of its bytes, and the description comes on top."""

SETTLE_SECONDS = 2
"""How long a change waits for a program that reads the records and so keeps a value that went in
their log. The server answers nobody else meanwhile."""

# Letters and digits of ASCII alone: every system takes a name of them, and `\w` would let through
# those of every script.
_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]{0,127}")
_ENVIRONMENT = re.compile(r"[a-z0-9][a-z0-9-]{0,31}")

# The names of the variables whose values no word of a screen is to give away.
_SECRET = re.compile(r"(?i)(?:.*_)?(?:password|token|secret|key)")

# A value of these signs is the same to every reader of a file of variables.
_PLAIN = re.compile(r"[A-Za-z0-9_./:@%+,=-]*")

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


_OTHERS = stat.S_IRWXG | stat.S_IRWXO
"""What a mode says of the accounts that a file does not belong to."""

_ADDRESS = re.compile(r"/v1/owner/jobs/([^/]+)/variables(?:/(remove|value))?")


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


def _bad(sentence: str) -> Refused:
    return Refused(400, "bad_variable", sentence)


def _allow(sentence: str | bool | None) -> None:
    """Refuse what broke a rule with the sentence of the rule, and let the rest pass."""
    if sentence:
        raise _bad(sentence)


def read(text: str) -> list[dict]:
    """What a file of lines `NAME=value` holds, as `Variables.take` imports it: for each variable
    `{"line", "name", "value"}`, in the order of the lines.

    A value is everything behind the first `=`. Quotes and blanks belong to it, as Docker reads such
    a file. An empty line is passed over, and so is one that begins with `#`: it is not taken for a
    description, because a comment can hold what nobody else is to read, and a description stands in
    the list. Of a name that comes twice the later line counts.

    Any other line is refused by its number. Its text is not shown, not even what stands in front of
    a `=`: it can be a line of a key that goes over several lines.
    """
    found: dict[str, dict] = {}
    # Only a line feed ends a line here. `splitlines` would end one at signs that a value can have.
    for number, line in enumerate(text.removeprefix("\ufeff").split("\n"), 1):
        line = line.removesuffix("\r")
        if not line.strip() or line.startswith("#"):
            continue
        name, equals, value = line.partition("=")
        if not equals:
            raise _bad(f"line {number} is not NAME=value")
        if bad_name(name):
            raise _bad(f"line {number} is not NAME=value: a name takes letters, digits and "
                       "underscores, 128 at the most, and no digit in front")
        found.pop(name, None)       # so that the later line has its own place in the order
        found[name] = {"line": number, "name": name, "value": value}
    return list(found.values())


def written(values: dict[str, str]) -> tuple[str, list[str]]:
    """The text of a file of lines `NAME=value` with these values, and the names of those that stand
    in quotes in it.

    Readers of such files differ. Most take quotes away, and end a value without them at a blank or
    a `#`, where Docker takes every sign as it stands. So a value has quotes where it holds a sign
    on which they differ: single ones, between which nothing is changed, or double ones where it
    holds a single one itself, with a backslash before each sign that means something there. A value
    of several lines is refused, because no form of it is read by all.
    """
    lines, quoted = [], []
    for name, value in values.items():
        if "\n" in value or "\r" in value:
            raise _bad(f"{name} has several lines, which such a file cannot hold for every "
                       "reader: use `get` or `run`")
        if not _PLAIN.fullmatch(value):
            quoted.append(name)
            value = (f"'{value}'" if "'" not in value
                     else '"' + re.sub(r'[\\"$`]', r"\\\g<0>", value) + '"')
        lines.append(f"{name}={value}\n")
    return "".join(lines), quoted


def _shown(given: Any) -> str:
    """What was given for a name, as a sentence shows it: as it stands, or as JSON writes it where
    it is no text or could not be seen for what it is, as a blank, a line break or nothing."""
    if isinstance(given, str) and re.fullmatch(r"\S+", given) and given.isprintable():
        return given
    return json.dumps(given)


def _other_spelling(name: str, other: str, where: str) -> Refused:
    return _bad(f"{name} differs from {other} in {where} by its capitals alone, and Windows takes "
                "the two for one")


def _no_variable(job: str, environment: Any, name: Any) -> Refused:
    return Refused(404, "no_variable",
                   f"{job} has no variable {_shown(name)} in {_shown(environment)}")


def _changed_since(environment: str, name: str, present: int) -> Refused:
    return Refused(409, "changed_since", f"{environment}/{name} has another value by now than the "
                                         "one that you were shown", revision=present)


@contextlib.contextmanager
def _in_line(number: int):
    """Say in which line of a file it was that something is refused in the block."""
    try:
        yield
    except Refused as refused:
        raise Refused(refused.status, refused.code, f"line {number}: {refused}",
                      **refused.more) from None


class Variables:
    """The variables of one server, asked for one job at a time. `store` is the server's records,
    whose one connection and lock everything here goes over. Whether a job exists is for the caller
    to know."""

    def __init__(self, store):
        self._store = store
        self._narrowed = False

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
        variables and in the order of these."""
        return {row["name"]: row["value"] for row in self._given(job, environment)}

    def asked_one(self, job: str, environment: str, name: str) -> str:
        """The value that a tool gets for this name which asks for this environment. A name that
        neither the environment nor `default` has is refused with 404 `no_variable`."""
        values = self.asked(job, environment)
        if name not in values:
            raise _no_variable(job, environment, name)
        return values[name]

    def listed_for(self, job: str, environment: str = DEFAULT) -> list[dict]:
        """The variables that a tool gets which asks for this environment, in the order of their
        names. Each is as in `listed`, with the `environment` that it comes from."""
        return [{"name": row["name"], "environment": row["environment"],
                 "description": row["description"], "changed_at": row["changed_at"],
                 "revision": row["revision"], "empty": not row["value"]}
                for row in self._given(job, environment)]

    def secret(self, client: str) -> list[str]:
        """The values that are left out of the words on the screens of a pairing and in the chats of
        its job (`scrub.cleaned`), and are for that alone: those of its job, in every environment,
        that have `scrub.SHORT` characters or more and a name that ends in `password`, `token`,
        `secret` or `key`, with a `_` or nothing in front of it."""
        return [row["value"] for row in self._store._all(
            "SELECT v.name, v.value FROM clients c JOIN variables v ON v.job = c.job "
            "WHERE c.id = ? AND length(v.value) >= ?", (client, scrub.SHORT))
                if _SECRET.fullmatch(row["name"])]

    def secret_revision(self) -> int:
        """The revision of the last change to any variable that `secret` gives, whatever its job,
        and 0 where there is none. It says when a value came that was not left out before."""
        return max((row["revision"] for row in self._store._all(
            "SELECT name, revision FROM variables WHERE length(value) >= ?", (scrub.SHORT,))
                    if _SECRET.fullmatch(row["name"])), default=0)

    def _given(self, job: str, environment: str) -> list[sqlite3.Row]:
        """What a tool gets which asks for this environment: the variables of `default` and its own,
        and where both have a name its own. They are in the order of their names. An environment
        that is not there is refused."""
        rows = [] if bad_environment(environment) else self._store._all(
            "SELECT * FROM variables WHERE job = ? AND environment IN (?, ?) "
            "ORDER BY name, environment <> ?", (job, DEFAULT, environment, DEFAULT))
        if environment != DEFAULT and environment not in [row["environment"] for row in rows]:
            raise self._no_environment(job, environment)
        return list({row["name"]: row for row in rows}.values())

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
            went = outcome == "changed" and value not in (None, held["value"])
            if went:
                self._renew(db)
        if went:
            self._store.settle(SETTLE_SECONDS)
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
            self._renew(db)
        self._store.settle(SETTLE_SECONDS)

    def take(self, job: str, environment: str, entries: list[dict], way: str,
             seen: dict[str, int], dry: bool = False) -> dict:
        """Import the `entries` of a file (`read`) into an environment, all of them or none. Returns
        the names that were `added`, those that were `changed`, those that are the `same` as before,
        and as `quoted` those whose value begins and ends with the same quotation mark: many other
        readers would take these away.

        `seen` has the revisions of the variables that may be replaced, by their names. One that has
        another value and is not in it stops the import, and so does one that has another revision
        by now. With `dry` nothing is written and `seen` is not asked: the answer says what would
        come of each. A refusal has the number of the line and the name.
        """
        _allow(bad_environment(environment))
        told: dict[str, list[str]] = {"added": [], "changed": [], "same": [], "quoted": []}
        spelled: dict[str, dict] = {}
        with self._store.transaction() as db:
            writes = []
            for entry in entries:
                name, value = entry["name"], entry["value"]
                with _in_line(entry["line"]):
                    _allow(bad_name(name) or bad_value(name, value))
                    other = spelled.setdefault(name.lower(), entry)
                    if other["name"] != name:
                        raise _other_spelling(name, other["name"], f"line {other['line']}")
                    held = self._held(job, environment, name)
                    there = held["revision"]
                    if there and value != held["value"] and name not in seen and not dry:
                        raise Refused(409, "changed_since", f"{environment}/{name} has another "
                                                            "value already", revision=there)
                    outcome = self._outcome(job, environment, name, held,
                                            there if dry else seen.get(name, 0), value, None)
                told[outcome].append(name)
                if len(value) > 1 and value[0] == value[-1] and value[0] in "'\"":
                    told["quoted"].append(name)
                if outcome != "same" and not dry:
                    writes.append((name, way, outcome, value, held["description"]))
            for write in writes:
                self._write(db, job, environment, *write)
            went = bool(told["changed"]) and not dry
            if went:
                self._renew(db)
        if went:
            self._store.settle(SETTLE_SECONDS)
        return told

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
            raise _other_spelling(name, other["name"], other["environment"])
        return "added"

    def narrowed(self) -> bool:
        """Whether other accounts of this computer could use the directory of the records until a
        value was written, which closed it to them. It is told once, to who asks first."""
        told, self._narrowed = self._narrowed, False
        return told

    def _close_to_others(self) -> None:
        """Take from the other accounts of this computer what they may do with the directory of the
        records and with the files in it that hold a value, of which SQLite makes two anew at times
        and gives them the rights of the main one.

        JobOS makes the directory for its own account alone, but leaves one that was there as it is.
        The main file is made for every account to read, which the closed directory keeps them from.
        So `narrowed` tells of the directory alone. Windows is left as it is: a mode says nothing
        there.

        Raises `OSError` for what cannot be closed. No value is written then.
        """
        if files.WINDOWS:
            return
        records = self._store.path
        for path in (records.parent, records, Path(f"{records}-wal"), Path(f"{records}-shm")):
            with contextlib.suppress(FileNotFoundError):    # records without a log have none
                mode = stat.S_IMODE(os.stat(path).st_mode)
                if mode & _OTHERS:
                    os.chmod(path, mode & ~_OTHERS)
                    if os.stat(path).st_mode & _OTHERS:
                        raise PermissionError(
                            errno.EPERM, "other accounts of this computer can use it too, and the "
                                         "disk keeps no rights of files", str(path))
                    self._narrowed = self._narrowed or path == records.parent

    def _write(self, db: sqlite3.Connection, job: str, environment: str, name: str, way: str,
               outcome: str, value: str, description: str) -> None:
        self._close_to_others()     # each time, since the files can have been opened up again
        now = self._store.clock()
        revision = changes.made(db, now, way, f"variable_{outcome}", job, f"{environment}/{name}")
        db.execute("INSERT OR REPLACE INTO variables (job, environment, name, value, description, "
                   "changed_at, revision) VALUES (?, ?, ?, ?, ?, ?, ?)",
                   (job, environment, name, value, description, now, revision))

    @staticmethod
    def _renew(db: sqlite3.Connection) -> None:
        """Write every row of the table anew, in the transaction in which a value went.

        SQLite overwrites the row that it deletes (`secure_delete`). It also moves rows from page to
        page when others come and go, and what it leaves of a moved one in the unused part of a page
        is overwritten by nothing. When the whole table is emptied, each of its pages is.
        """
        rows = db.execute("SELECT * FROM variables").fetchall()
        db.execute("DELETE FROM variables")
        for row in rows:
            db.execute(f"INSERT INTO variables VALUES ({', '.join('?' * len(row))})", tuple(row))


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer the four requests for the variables of a job, and None for any other. The listener has
    let the request through its gate for the owner's addresses before, and a page key through to
    what `jobos.server.page` lets it read and change.

        GET  .../variables          `{"environments", "unsettled"}`: `Variables.listed`, and whether
                                    a value that went can still be read in the log of the records
        POST .../variables          add or change one (`Variables.set`): `{"outcome", "narrowed",
                                    "environments"}`, with 201 for one that was added. `value` or
                                    `description` may be left out and stays then
        POST .../variables/remove   remove one: `{"environments"}`
        POST .../variables/value    `{"value", "revision"}` of exactly the one that is named

    A value is asked for with a body, because the listener logs the address of a request. The answer
    is sent as one of the page, whoever asks, so that nothing on its way keeps a copy.
    """
    match = _ADDRESS.fullmatch(path)
    what = match and match[2]
    if not match or method != "POST" and (method != "GET" or what):
        return None
    store = handler.service.store
    kept = store.variables
    if what == "value":
        handler.of_page = True
    job = store.job(match[1])["slug"]
    if method == "GET":
        return 200, {"environments": kept.listed(job), "unsettled": store.unsettled()}
    if what == "value":
        body = _body(handler, "environment", "name")
        value, revision = kept.value(job, body.get("environment"), body.get("name"))
        return 200, {"value": value, "revision": revision}
    if what == "remove":
        body = _body(handler, "environment", "name", "revision")
        kept.remove(job, body.get("environment"), body.get("name"), handler.way,
                    body.get("revision"))
        return 200, {"environments": kept.listed(job)}
    body = _body(handler, "environment", "name", "value", "description", "revision",
                 most=BODY_BYTES)
    outcome = kept.set(job, body.get("environment"), body.get("name"), handler.way,
                       body.get("revision"), body.get("value"), body.get("description"))
    return 201 if outcome == "added" else 200, {
        "outcome": outcome, "narrowed": kept.narrowed(), "environments": kept.listed(job)}


def _body(handler, *named: str, **most: int) -> dict:
    """The body of a request. A key that it does not name is refused, so that one that is spelled
    wrong is noticed, and one that is left out is for the rules to miss."""
    body = handler._json(**most)
    others = sorted(set(body) - set(named))
    if others:
        raise Refused(400, "bad_request", f"this request takes {', '.join(named)} and not: "
                                          f"{', '.join(others)}")
    return body
