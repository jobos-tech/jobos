"""Which job has a bot in Telegram, who may use it and as what, and who has written to it.

This is the one list of the people of a bot. Everybody who presses a button is looked up here at
that moment, and so is everybody who gets a message when it goes out. So nobody keeps a list of
their own of whom they write to.

A bot has one owner, who is whoever said "that is me" when it was connected. The role goes to
somebody else only when the owner hands it over. The owner lets everybody else in and takes them
out, and so do the admins, but for other admins (`may_change`).

The token of a bot is not in the records. It lies in a file of its own that the person's account
alone can read (`token_file`).
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from typing import NamedTuple

from jobos import files, paths
from jobos.server import changes
from jobos.server.bot.feature import ROLES, TITLES, Person
from jobos.server.refused import Refused

TABLES = """
CREATE TABLE IF NOT EXISTS bots (
    job          TEXT PRIMARY KEY REFERENCES jobs(slug),
    number       INTEGER NOT NULL,           -- Telegram's number of the bot
    name         TEXT NOT NULL,              -- the name behind its @
    connected_at REAL NOT NULL,
    message      INTEGER NOT NULL DEFAULT 0, -- the newest one when it was connected
    first        INTEGER NOT NULL DEFAULT 0, -- the first update that is still to be handled
    begun        INTEGER NOT NULL DEFAULT 0, -- the last update whose handling began
    update_at    REAL,                       -- when that was
    well_at      REAL,                       -- when Telegram last answered the server
    failed_at    REAL,                       -- since when it does not, NULL while it does
    failure      TEXT NOT NULL DEFAULT ''    -- why not, in a sentence
);
CREATE TABLE IF NOT EXISTS bot_people (
    job        TEXT NOT NULL REFERENCES bots(job) ON DELETE CASCADE,
    person     INTEGER NOT NULL,             -- Telegram's number of the account
    name       TEXT NOT NULL,
    at         TEXT NOT NULL,                -- the name behind the @, empty without one
    role       TEXT NOT NULL,                -- a word of `feature.ROLES`
    since      REAL NOT NULL,                -- when they were let in
    blocked_at REAL,                         -- when it was found that they have blocked the bot
    PRIMARY KEY (job, person)
);
CREATE TABLE IF NOT EXISTS bot_strangers (
    job     TEXT NOT NULL REFERENCES bots(job) ON DELETE CASCADE,
    person  INTEGER NOT NULL,
    name    TEXT NOT NULL,
    at      TEXT NOT NULL,
    last_at REAL NOT NULL,                   -- when they last wrote
    told_at REAL,                            -- when the owner and the admins were told of them
    PRIMARY KEY (job, person)
);
"""

AS = {"owner": "the owner", "admin": "an admin", "subscriber": "a subscriber",
      "maintenance": "there for maintenance only"}
"""What somebody is, in a sentence."""

KNOWN = 7 * 86400.0
"""For how many seconds it is kept that somebody without a role wrote to the bot. The owner and the
admins are told of the same person once in that time."""

TOLD_A_DAY = 5
"""Of how many people without a role they are told in a day. Strangers try the names of bots."""

COUNTS = 2 * 86400.0
"""For how many seconds after an update the number of the next one can be told from it. Telegram
keeps an update for a day, and after a week without one it goes on with a number of its choice."""


class Bot(NamedTuple):
    """The bot of a job as the records have it."""

    job: str
    number: int
    name: str
    connected_at: float
    well_at: float | None
    failed_at: float | None
    failure: str


class Stranger(NamedTuple):
    """Somebody who wrote to a bot and has no role in it."""

    number: int
    name: str
    at: str
    last_at: float


def install(connection: sqlite3.Connection) -> None:
    """Create the tables in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


def token_file(dirs: paths.Dirs, job: str) -> Path:
    """Where the token of a job's bot lies, for the person's account alone."""
    return dirs.state / "bots" / f"{job}.token"


def token(dirs: paths.Dirs, job: str) -> str:
    """The token of a job's bot, empty where there is none that can be read."""
    try:
        return files.patiently(token_file(dirs, job).read_text, "utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""


def link(name: str) -> str:
    """Where somebody opens a bot and presses Start."""
    return f"https://t.me/{name}"


def may_change(by: str | None, had: str | None, to: str | None) -> bool:
    """Whether somebody who is `by` may make somebody who was `had` into `to`. None stands for
    whoever has no role, before it or after it. Nobody makes an owner this way or takes the role
    from one: it is handed over (`People.hand_over`)."""
    if "owner" in (had, to):
        return False
    return by == "owner" or by == "admin" and "admin" not in (had, to)


def sender(account: dict) -> tuple[int, str, str]:
    """An account as Telegram describes it: its number, what it calls itself, and the name behind
    its @. The name is somebody's own choice and stands in a terminal, a log and a message, so it is
    one line here, of the signs that are printed."""
    name = " ".join(filter(None, (account.get("first_name"), account.get("last_name"))))
    name = "".join(sign if sign.isprintable() else " " for sign in name)
    return account["id"], " ".join(name.split()), account.get("username") or ""


def called(name: str, at: str = "") -> str:
    """How somebody is named in a sentence. The name is theirs to choose, so it stands in quotation
    marks and on one line, and it cannot end them."""
    name = " ".join(name.replace('"', "'").split())[:60] or "somebody without a name"
    return f'"{name}"' + (f" (@{at})" if at else "")


class People:
    """The bots of all jobs and their people, over the server's records."""

    def __init__(self, store):
        self._store = store

    # The bot

    def bots(self) -> list[Bot]:
        return [Bot(*row) for row in self._store._all(
            f"SELECT {', '.join(Bot._fields)} FROM bots ORDER BY job")]

    def bot(self, job: str) -> Bot | None:
        row = self._store._one(f"SELECT {', '.join(Bot._fields)} FROM bots WHERE job = ?", (job,))
        return Bot(*row) if row else None

    def free(self, number: int) -> None:
        """Raise `Refused` where a job has the bot of this number already."""
        for bot in self.bots():
            if bot.number == number:
                raise Refused(409, "bot_of_another_job", f"@{bot.name} is the bot of "
                              f"{bot.job} already, and each job needs one of its own")

    def connect(self, job: str, number: int, name: str, owner: Person, first: int = 0,
                way: str = "command", message: int = 0) -> None:
        """A job has a bot from now on, and `owner` is its owner. `first` is the number of the first
        update that is to be handled, and `way` the one of the line in the record of changes, here
        and below. `message` is the number of the newest message that somebody wrote to the bot by
        themselves (`is_earlier`). Raises `Refused` where the job has a bot, or the bot a job."""
        with self._store.transaction() as db:
            if self.bot(job):
                raise Refused(409, "has_bot", f"{job} has a bot already")
            self.free(number)
            now = self._store.clock()
            db.execute("INSERT INTO bots (job, number, name, connected_at, message, first, begun, "
                       "update_at) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                       (job, number, name, now, message, first, first - 1 if first else 0, now))
            db.execute("INSERT INTO bot_people (job, person, name, at, role, since) "
                       "VALUES (?, ?, ?, ?, 'owner', ?)",
                       (job, owner.number, owner.name, owner.at, now))
            changes.made(db, now, way, "bot_connected", job, name)

    def disconnect(self, job: str, way: str = "command") -> bool:
        """Forget the bot of a job with its people and with what it was still to say. Returns
        whether there was one."""
        with self._store.transaction() as db:
            there = self.bot(job)
            if there:
                db.execute("DELETE FROM bots WHERE job = ?", (job,))
                changes.made(db, self._store.clock(), way, "bot_disconnected", job, there.name)
        return there is not None

    def is_earlier(self, job: str, message: int) -> bool:
        """Whether a message is from before the bot was connected to the job. The messages of a bot
        with all its people are counted in one row."""
        row = self._store._one("SELECT message FROM bots WHERE job = ?", (job,))
        return row is not None and message < row[0]

    def well(self, job: str) -> None:
        """Telegram answered just now."""
        with self._store.transaction() as db:
            db.execute("UPDATE bots SET well_at = ?, failed_at = NULL, failure = '' WHERE job = ?",
                       (self._store.clock(), job))

    def failed(self, job: str, why: str) -> None:
        """Telegram does not answer, and `why`. The time stays that of the first of these."""
        with self._store.transaction() as db:
            db.execute("UPDATE bots SET failed_at = COALESCE(failed_at, ?), failure = ? "
                       "WHERE job = ?", (self._store.clock(), why, job))

    # What came from Telegram

    def _counts(self, job: str, column: str) -> int:
        row = self._store._one(f"SELECT {column}, update_at FROM bots WHERE job = ?", (job,))
        if row is None or row[1] is None or self._store.clock() - row[1] > COUNTS:
            return 0
        return row[0]

    def first(self, job: str) -> int:
        """The number of the first update that is still to be handled, 0 where nobody can say."""
        return self._counts(job, "first")

    def begin(self, job: str, update: int) -> bool:
        """The handling of an update begins. False where it had begun before: the server ended in
        the middle of it, and nobody knows how far it came."""
        with self._store.transaction() as db:
            if update <= self._counts(job, "begun"):
                return False
            db.execute("UPDATE bots SET begun = ?, update_at = ? WHERE job = ?",
                       (update, self._store.clock(), job))
            return True

    def handled(self, job: str, update: int) -> None:
        """An update was handled, so the next one is the first that is still to be."""
        with self._store.transaction() as db:
            db.execute("UPDATE bots SET first = ?, update_at = ? WHERE job = ?",
                       (update + 1, self._store.clock(), job))

    # Its people

    def all(self, job: str, least: str = "maintenance") -> list[Person]:
        """Everybody of at least the role `least`: the owner first, then by role and name."""
        found = [_person(row) for row in self._store._all(
            "SELECT person, name, role, at, blocked_at FROM bot_people WHERE job = ?", (job,))]
        return sorted((person for person in found if person.may(least)),
                      key=lambda person: (-ROLES.index(person.role), person.name.casefold(),
                                          person.number))

    def person(self, job: str, number: int) -> Person | None:
        row = self._store._one("SELECT person, name, role, at, blocked_at FROM bot_people "
                               "WHERE job = ? AND person = ?", (job, number))
        return _person(row) if row else None

    def since(self, job: str, number: int) -> float:
        """When somebody was let in."""
        row = self._store._one("SELECT since FROM bot_people WHERE job = ? AND person = ?",
                               (job, number))
        return row[0] if row else float("inf")

    def give(self, job: str, by: str | None, number: int, role: str | None,
             way: str = "command") -> Person | None:
        """Give somebody a role, or with None take them out. `by` is the role of whoever does it.
        The person is one of the bot's or one who wrote to it. Returns them as they are now.

        Raises `Refused` for whom nobody knows, and for what `by` may not do."""
        if role is not None and role not in ROLES:
            raise Refused(400, "no_role", f"there is no role {role}; there are {', '.join(ROLES)}")
        with self._store.transaction() as db:
            there = self.person(job, number)
            stranger = self._stranger(job, number) if there is None else None
            if there is None and (stranger is None or role is None):
                raise Refused(404, "no_person", "nobody of that number is on this bot or has "
                                                "written to it in the last seven days")
            had = there.role if there else None
            if not may_change(by, had, role):
                raise Refused(403, "not_yours", _not_yours(by, had, role))
            now = self._store.clock()
            if role is None:
                db.execute("DELETE FROM bot_people WHERE job = ? AND person = ?", (job, number))
                changes.made(db, now, way, "bot_person_removed", job, str(number))
                return None
            if role == had:
                return there
            if there:
                db.execute("UPDATE bot_people SET role = ? WHERE job = ? AND person = ?",
                           (role, job, number))
            else:
                db.execute("INSERT INTO bot_people (job, person, name, at, role, since) "
                           "VALUES (?, ?, ?, ?, ?, ?)",
                           (job, number, stranger.name, stranger.at, role, now))
                db.execute("DELETE FROM bot_strangers WHERE job = ? AND person = ?", (job, number))
            changes.made(db, now, way, "bot_role", job, f"{number}: {role}")
        return self.person(job, number)

    def hand_over(self, job: str, by: str | None, number: int, way: str = "command") -> Person:
        """Make somebody of the bot its owner. Who was the owner is an admin then. Raises
        `Refused` for whoever is not the owner, and for somebody who is not on the bot."""
        with self._store.transaction() as db:
            if by != "owner":
                raise Refused(403, "not_yours", "the owner alone hands the bot over")
            there = self.person(job, number)
            if there is None:
                raise Refused(404, "no_person", "nobody of that number is on this bot")
            if there.role == "owner":
                return there
            db.execute("UPDATE bot_people SET role = 'admin' WHERE job = ? AND role = 'owner'",
                       (job,))
            db.execute("UPDATE bot_people SET role = 'owner' WHERE job = ? AND person = ?",
                       (job, number))
            changes.made(db, self._store.clock(), way, "bot_role", job, f"{number}: owner")
        return self.person(job, number)

    def seen(self, job: str, number: int, name: str, at: str) -> None:
        """Somebody of the bot wrote or pressed something, under this name. So they have not
        blocked it."""
        there = self.person(job, number)
        if there and (there.name, there.at, there.blocked) != (name, at, False):
            with self._store.transaction() as db:
                db.execute("UPDATE bot_people SET name = ?, at = ?, blocked_at = NULL "
                           "WHERE job = ? AND person = ?", (name, at, job, number))

    def blocked(self, job: str, number: int) -> None:
        """Somebody has blocked the bot. They stay on the list, and nothing is sent to them until
        they write again."""
        with self._store.transaction() as db:
            db.execute("UPDATE bot_people SET blocked_at = COALESCE(blocked_at, ?) "
                       "WHERE job = ? AND person = ?", (self._store.clock(), job, number))

    # Who has none of the roles

    def wrote(self, job: str, number: int, name: str, at: str) -> bool:
        """Somebody without a role wrote to the bot. Returns whether the owner and the admins are
        to be told now: once in `KNOWN` for each person, and of `TOLD_A_DAY` people in a day."""
        now = self._store.clock()
        with self._store.transaction() as db:
            db.execute("DELETE FROM bot_strangers WHERE job = ? AND last_at < ?",
                       (job, now - KNOWN))
            db.execute("INSERT INTO bot_strangers (job, person, name, at, last_at) "
                       "VALUES (?, ?, ?, ?, ?) ON CONFLICT (job, person) DO UPDATE SET "
                       "name = excluded.name, at = excluded.at, last_at = excluded.last_at",
                       (job, number, name, at, now))
            [before] = db.execute("SELECT told_at FROM bot_strangers WHERE job = ? AND person = ?",
                                  (job, number)).fetchone()
            [lately] = db.execute("SELECT COUNT(*) FROM bot_strangers WHERE job = ? "
                                  "AND told_at > ?", (job, now - 86400)).fetchone()
            if before is not None and now - before < KNOWN or lately >= TOLD_A_DAY:
                return False
            db.execute("UPDATE bot_strangers SET told_at = ? WHERE job = ? AND person = ?",
                       (now, job, number))
            return True

    def strangers(self, job: str) -> list[Stranger]:
        """Who wrote to the bot in the last seven days and has no role, the newest first."""
        return [Stranger(*row) for row in self._store._all(
            "SELECT person, name, at, last_at FROM bot_strangers WHERE job = ? AND last_at >= ? "
            "ORDER BY last_at DESC, person", (job, self._store.clock() - KNOWN))]

    def _stranger(self, job: str, number: int) -> Stranger | None:
        return next((one for one in self.strangers(job) if one.number == number), None)


def _person(row: sqlite3.Row) -> Person:
    number, name, role, at, blocked_at = row
    return Person(number, name, role, at, blocked_at is not None)


def _not_yours(by: str | None, had: str | None, to: str | None) -> str:
    """Why somebody may not do that, for a person."""
    if "owner" in (had, to):
        return "the owner stays the owner until they hand the bot over"
    if by == "admin":
        return "the owner alone makes admins and takes them out"
    return f"that takes the role {TITLES['admin']}"
