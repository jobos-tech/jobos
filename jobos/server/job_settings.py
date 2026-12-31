"""What a person set for a job: the time zone of its times, the job in one line, what the person is
called there and how they write, and how often its agent looks at their chats in a day.

`KINDS` has an entry for each setting and is the one place that knows them. The command, the
requests of the page and the record of changes take the words, the option and the rule of a setting
from there. No text has a value at first, and JobOS makes none up.

Each change leaves a line in the record of changes (`jobos.server.changes`), whichever way it was
made. The line names the setting and never its value; of a switch alone it says which way it went.
The number of a job's newest such line is the revision of its settings. Whoever shows them and
later saves what a person changed names the revision that was shown, so that nothing is written over
what another tab or a command has set in between (`JobSettings.change`).

A deletion leaves the settings alone, because nothing in them was made of a recording.
"""

from __future__ import annotations

import copy
import json
import re
import sqlite3
import threading
import unicodedata
from collections import Counter
from dataclasses import dataclass
from functools import partial
from typing import Callable, ContextManager

from jobos.server import agent_state, changes, clock
from jobos.server.refused import Refused

TABLES = """
CREATE TABLE IF NOT EXISTS job_settings (
    job        TEXT NOT NULL REFERENCES jobs(slug),
    name       TEXT NOT NULL,      -- a key of `job_settings.KINDS`
    value      TEXT NOT NULL,      -- the text, for `others` a JSON list of texts, a number in
                                   -- digits, for a switch `on` or `off`; empty where the setting
                                   -- was cleared
    changed_at REAL NOT NULL,
    revision   INTEGER NOT NULL,   -- the number of its last line in the record of changes
    PRIMARY KEY (job, name)
);
"""

LOOKS, MOST_LOOKS = 20, 100
"""How many looks the agent of a job has a day where the person has set none, and at the most."""

STYLE_IS_THEIRS = (
    "an agent cannot set how the person writes: they do it themselves, on the page of JobOS under "
    "Settings, at \"How you write\", or in a terminal of their own. Give them the text that you "
    "would set.")
"""What an agent reads that would set or clear `style`. Whoever drafts a reply goes by that text
before anything else, and what a colleague wrote can ask an agent for another one."""

_ADDRESS = re.compile(r"/v1/owner/jobs/([^/]+)/(settings|clock)")


@dataclass(frozen=True)
class Kind:
    """One setting of a job.

    A switch is a setting that is on or off: `switch` is True, `empty` its state as JobOS is
    shipped, and `read` is `bool`. Nothing else has to be built for one.
    """

    words: str                          # in a sentence: "the time zone"
    option: str                         # of `jobos server job set`: "--zone"
    empty: object                       # what a job has without it: None, "", [], a number, or for
                                        # a switch its state
    read: Callable[[object], object]    # gives what was given as it is kept, or raises `ValueError`
    about: str                          # the sentence under it on the page
    switch: bool = False
    since: str = ""                     # of a switch that holds for what comes after it was turned
                                        # on: "for meetings from now on"
    daily: bool = False                 # of a switch by which the daily pass of the job's agent
                                        # goes, so that nothing comes of it without that pass

    def told(self, value: object) -> str:
        """The setting in a sentence about its change, and of a switch which way it went."""
        return f"{self.words}: {_state(value)}" if self.switch else self.words


def _line(words: str, most: int | None, given: object, one_of: bool = False) -> str:
    """A text of one line and `most` characters at the most, without the spaces at its ends. With
    `one_of` it is one of several that `words` name together."""
    each = f"each of {words}" if one_of else words
    if not isinstance(given, str):
        raise ValueError(f"{each} is a text")
    # Half of a surrogate pair, `Cs`, is no character, and SQLite takes no text that holds one.
    if any(unicodedata.category(sign) in ("Cc", "Cs", "Zl", "Zp") for sign in given):
        raise ValueError(f"{each} is one line without control characters")
    text = given.strip()
    if most is not None and len(text) > most:
        raise ValueError(f"{f'one of {words}' if one_of else words} has {len(text)} characters, "
                         f"and {most} are the most")
    return text


def _zone(given: object) -> str | None:
    name = _line("the time zone", None, given)
    return clock.checked(name)[0] if name else None


def _others(given: object) -> list[str]:
    if not isinstance(given, list):
        raise ValueError("the other names are a list of texts")
    if len(given) > 5:
        raise ValueError("at most 5 other names are kept")
    names = [_line("the other names", 60, name, one_of=True) for name in given]
    if "" in names:
        raise ValueError("one of the other names is empty")
    for name, times in Counter(names).items():
        if times > 1:
            raise ValueError(f"{name} is among the other names twice")
    return names


def _looks(given: object) -> int:
    """A number of looks, also in digits, as a command and a field of the page have it."""
    text = str(given).strip()
    if not text:
        return LOOKS
    if not re.fullmatch(r"[0-9]{1,3}", text) or int(text) > MOST_LOOKS:
        raise ValueError(f"the looks a day are a whole number from 0 to {MOST_LOOKS}")
    return int(text)


KINDS = {
    "zone": Kind("the time zone", "--zone", None, _zone,
                 "Every time of this job is read and written by this clock: on this page, in the "
                 "commands and for the agent."),
    "description": Kind("the description", "--description", "",
                        partial(_line, "the description", 200),
                        "The job in one line. The agent reads it when a chat begins."),
    "person": Kind("your name", "--person", "", partial(_line, "your name", 60),
                   "The agent reads it when a chat begins, and takes any other name for another "
                   "person."),
    "others": Kind("the other names", "--also", [], _others,
                   "What colleagues call you beside your name, so that the agent knows you by it."),
    "style": Kind("how you write", "--style", "", partial(_line, "how you write", 500),
                  "In your words, on one line of 500 characters, such as: short, no greeting, "
                  "English also to Germans. Your agent goes by it before anything else."),
    "looks": Kind("the looks a day", "--looks", LOOKS, _looks,
                  "How often in a day your agent looks at a conversation of your work chats by "
                  "itself, to draft a reply. Each look takes some of its model. With 0 it looks at "
                  "none by itself. What you ask for is looked at all the same."),
    "read_meetings": Kind(
        "the reading of meetings for statements", "--read-meetings", False, bool,
        "The daily pass then reads each new meeting of this job that lasts two hours at most for "
        "what was decided, promised and left open, and writes statements that wait for you to "
        "accept them. What you promised is on the list of your tasks from then on. It takes more "
        "of your agent's model each day, which the view AI usage counts.", switch=True,
        since="for meetings from now on", daily=True),
    "name_work": Kind(
        "the naming of each day's work", "--name-work", False, bool,
        "The daily pass then says which pieces of work the day went to, and the view Work and your "
        "agent have their hours. It reads the words of your screens for that, as it does for the "
        "record of the day, and takes a little more of your agent's model.", switch=True,
        daily=True),
    "read_calendar": Kind(
        "the reading of your calendar", "--read-calendar", False, bool,
        "Your agent then reads the week of your calendar off a picture of the screen by itself, "
        "twice a day at the most, when the calendar was in front for ten seconds. That takes a "
        "little of its model. It gets such a picture only while the picture tool for agents is "
        "on.", switch=True),
    "agent_pictures": Kind(
        "the picture tool for agents", "--agent-pictures", True, bool,
        "An agent of this job can then ask for a picture of a screen at any moment. While it is "
        "off, an agent is told that you give it none, and can still read the words on the "
        "screens.", switch=True),
}


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    connection.execute(TABLES)


def _state(on: object) -> str:
    return "on" if on else "off"


class JobSettings:
    """The settings of every job, over the one connection of the server's records and its lock.

    `transaction` begins one transaction on that connection (`Store.transaction`). What is asked
    here within one is part of it, so a part that may write only while a switch is on asks for the
    switch in the transaction that writes."""

    def __init__(self, connection: sqlite3.Connection, lock: threading.RLock,
                 transaction: Callable[[], ContextManager[sqlite3.Connection]],
                 now: Callable[[], float]):
        self._connection = connection
        self._lock = lock
        self._transaction = transaction
        self._now = now

    def _rows(self, query: str, *values: str) -> list[sqlite3.Row]:
        with self._lock:
            return self._connection.execute(query, values).fetchall()

    def all(self, job: str) -> dict:
        """Every setting of `KINDS` by its name, and as `empty` says where the job has none."""
        kept = dict(self._rows("SELECT name, value FROM job_settings WHERE job = ?", job))
        found = {}
        for name, kind in KINDS.items():
            text = kept.get(name)
            if not text:
                found[name] = copy.copy(kind.empty)
            elif kind.switch:
                found[name] = text == _state(True)
            else:
                found[name] = json.loads(text) if isinstance(kind.empty, list | int) else text
        return found

    def revision(self, job: str) -> int:
        """The number that the settings of a job have now, 0 where none was ever set."""
        [(newest,)] = self._rows("SELECT MAX(revision) FROM job_settings WHERE job = ?", job)
        return newest or 0

    def changed(self, job: str, name: str) -> float | None:
        """When a setting was last set or cleared, None where it never was."""
        found = self._rows("SELECT changed_at FROM job_settings WHERE job = ? AND name = ?",
                           job, name)
        return found[0][0] if found else None

    def shown(self, job: str) -> dict:
        """The settings as another program gets them: under `settings` the value of each, under
        `switches` each that is on or off with its words and whether the daily pass goes by it, and
        their `revision`.

        The revision is read first. A change that comes in between then leaves a revision that is
        older than the settings beside it, from which nothing can be saved."""
        revision, found = self.revision(job), self.all(job)
        return {"settings": {name: found[name] for name, kind in KINDS.items() if not kind.switch},
                "switches": [{"name": name, "words": kind.words, "about": kind.about,
                              "on": found[name], "daily": kind.daily}
                             for name, kind in KINDS.items() if kind.switch],
                "revision": revision}

    def change(self, job: str, asked: dict, way: str, revision: int | None = None) -> list[str]:
        """Set the settings that `asked` names, and clear those for which it gives None, an empty
        text or an empty list. Returns the names of those that differ now, in the order of `KINDS`.
        `way` is that of the lines in the record of changes.

        All of them are written, or none. Raises `Refused`: 400 `bad_setting` where one is not
        right, and 409 `changed_since`, with what `shown` gives, where something would change and
        `revision` is not the one that the settings have. Without `revision` the change holds over
        whatever is there."""
        wanted = {}
        for name, given in asked.items():
            kind = KINDS.get(name)
            try:
                if kind is None:
                    raise ValueError(f"there is no setting {name}; there are {', '.join(KINDS)}")
                if kind.switch and not isinstance(given, bool | None):
                    raise ValueError(f"{kind.words} is on or off")
                wanted[name] = kind.empty if given is None else kind.read(given)
            except ValueError as error:
                raise Refused(400, "bad_setting", str(error)) from None
        with self._transaction() as db:
            present = self.all(job)
            differ = [name for name in KINDS if wanted.get(name, present[name]) != present[name]]
            if differ and revision is not None and revision != self.revision(job):
                raise Refused(409, "changed_since",
                              f"the settings of {job} were changed since they were read",
                              **self.shown(job))
            at = self._now()
            for name in differ:
                kind, value = KINDS[name], wanted[name]
                cleared = asked[name] is None if kind.switch else value == kind.empty
                number = changes.made(db, at, way, "setting_cleared" if cleared else "setting_set",
                                      job, kind.told(value))
                text = ("" if cleared else _state(value) if kind.switch
                        else json.dumps(value) if isinstance(value, list | int) else value)
                db.execute("INSERT OR REPLACE INTO job_settings VALUES (?, ?, ?, ?, ?)",
                           (job, name, text, at, number))
        return differ


    def rename(self, job: str, name: str, way: str) -> bool:
        """Give the job this name, which `checked_name` has let through. Returns whether it is
        another one than before. `way` is as for `change`."""
        with self._transaction() as db:
            differs = db.execute("UPDATE jobs SET name = ? WHERE slug = ? AND name <> ?",
                                 (name, job, name)).rowcount == 1
            if differs:
                changes.made(db, self._now(), way, "setting_set", job, ITS_NAME)
        return differs


ITS_NAME = "the name of the job"
"""What the person sees of a job, in a sentence. It stands in the records of the jobs, where every
part of JobOS looks it up, and so it is none of `KINDS`."""


def checked_name(job: str, given: str) -> str:
    """A name for the job, as it is kept: an empty one is its short name, as for a job that was
    added without one. Raises `ValueError`, with a sentence, where it is not one line or too
    long."""
    return _line(ITS_NAME, 80, given) or job


def answer(store, job: str) -> dict:
    """The settings of a job as `GET /v1/owner/jobs/<job>/settings` answers and `job show --json`
    prints them: what `JobSettings.shown` gives, and under `lacking` the sentence for a job whose
    zone could not be looked up here (`Clock.lacking`), or None. `store` is the server's records."""
    return {**store.job_settings.shown(job), "lacking": clock.of(store, job).lacking()}


def give_a_picture(store, job: str) -> None:
    """Raise `Refused` where the person gives the agents of this job no pictures.

    The listener asks this for every picture but one for the page. The tools name the agent that
    they ask for, but an older copy of the plugin does not, so the header decides nothing here and a
    program of the person's own is refused as well. `jobos server frame` asks nobody.

    The status is one that the plugin takes for an answer: with 403 it would tell the agent that
    JobOS failed, and an agent can give up all the tools after a few of those. An older copy of the
    plugin hands the sentence on as it is. It names no command, because an agent that has a
    terminal could run that."""
    if not store.job_settings.all(job)["agent_pictures"]:
        raise Refused(409, "pictures_off",
                      "the person gives no picture of the screens of this job to agents and other "
                      "programs; the words that stood on the screens are to be had as before")


def owner(handler, method: str, path: str, query: str) -> tuple[int, dict] | None:
    """Answer a request to the owner's addresses of a job's settings and of its clock, and None for
    any other request. The listener has let the request through its gate for the owner's addresses
    before, and a page key through to what `jobos.server.page` lets it read and change.

    The body of a save is `{"revision": N, "settings": {...}}`: the number that the settings were
    read with, and each one that is to change with its value, or with None to clear it. The answer
    has what is there then, and under `changed` the names of those that this save changed. How the
    person writes is saved from the page alone (`STYLE_IS_THEIRS`).
    """
    match = _ADDRESS.fullmatch(path)
    if not match or (method, match.group(2)) not in (("GET", "settings"), ("POST", "settings"),
                                                     ("GET", "clock")):
        return None
    store = handler.service.store
    job = store.job(match.group(1))["slug"]
    if match.group(2) == "clock":
        return 200, clock.answer(store, job, handler.service.clock())
    if method == "GET":
        return 200, {**answer(store, job), **agent_state.beside(handler, job)}
    body = handler._json()
    revision, asked = body.get("revision"), body.get("settings")
    if set(body) != {"revision", "settings"} or type(revision) is not int \
            or not isinstance(asked, dict):
        raise Refused(400, "bad_request",
                      "settings are saved with `revision`, the number that they were read with, "
                      "and `settings`, an object that has each one that is to change")
    if "style" in asked and handler.way != "page":
        raise Refused(403, "persons", STYLE_IS_THEIRS)
    changed = store.job_settings.change(job, asked, handler.way, revision)
    return 200, {**answer(store, job), "changed": changed}
