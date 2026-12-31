"""What the bot of a job gives a part, and the way on which everything leaves it.

A part has a `Desk` for each job that has a bot (`Press.desk`, `Feature.desk`). It tells everybody
of a role something (`Desk.tell`), shows one person something (`Desk.show`), asks one a question
(`Desk.ask`), and leaves work that takes longer to a thread of the bot (`Desk.later`).

A `Line` is the way out of one bot. It keeps what Telegram asks of a bot, so that no part has to
know it: a second between two messages to one person, and the rest that Telegram orders when there
were too many. Two messages to one person go out in the order in which they were given.

What is told lies in the records until everybody has it or its time is over (`Outbox`), so a server
that is started anew goes on with it. That it is on its way to somebody is written down before it is
sent. So a message is sent to nobody twice: where nobody can say whether one arrived, it is not sent
again. Its words go as soon as they are not needed any more, and with every deletion of the job,
because they can repeat what was recorded. That there was such a message stays, by its key.

To whom something goes is asked of the list of people when it goes out (`jobos.server.bot.people`).
"""

from __future__ import annotations

import contextlib
import json
import logging
import secrets
import sqlite3
import threading
import time
import traceback
from typing import Callable, NamedTuple

from jobos.server import changes
from jobos.server.bot.feature import (MENU, Bold, Button, Exact, Feature, Person, Screen, reaches,
                                      written)
from jobos.server.bot.telegram import Telegram, TelegramError

TABLES = """
CREATE TABLE IF NOT EXISTS bot_messages (
    number  INTEGER PRIMARY KEY AUTOINCREMENT,
    job     TEXT NOT NULL REFERENCES bots(job) ON DELETE CASCADE,
    kind    TEXT NOT NULL,                   -- a word of `desk.KINDS`
    key     TEXT NOT NULL,                   -- what makes it one message of its kind
    part    TEXT NOT NULL,                   -- whose buttons it has
    least   TEXT NOT NULL,                   -- the least role that gets it
    only    INTEGER,                         -- whom alone it is for, NULL for everybody of the role
    quiet   INTEGER NOT NULL,
    made_at REAL NOT NULL,
    until   REAL NOT NULL,                   -- when it is too late for it
    done_at REAL,                            -- when nobody was left who was to get it
    UNIQUE (job, kind, key)
);
CREATE TABLE IF NOT EXISTS bot_words (
    message INTEGER PRIMARY KEY REFERENCES bot_messages(number) ON DELETE CASCADE,
    screen  TEXT NOT NULL                    -- as JSON, gone once the message is done
);
CREATE TABLE IF NOT EXISTS bot_sent (
    message INTEGER NOT NULL REFERENCES bot_messages(number) ON DELETE CASCADE,
    person  INTEGER NOT NULL,                -- to whom it was sent, or may have been
    PRIMARY KEY (message, person)
);
CREATE TABLE IF NOT EXISTS bot_asked (
    job     TEXT NOT NULL REFERENCES bots(job) ON DELETE CASCADE,
    person  INTEGER NOT NULL,
    part    TEXT NOT NULL,
    what    TEXT NOT NULL,                   -- what the part gave with the question
    message INTEGER NOT NULL,                -- the message with the question
    least   TEXT NOT NULL,                   -- the least role whose answer counts
    until   REAL NOT NULL,
    PRIMARY KEY (job, person)
);
CREATE TABLE IF NOT EXISTS bot_work (        -- what the bot is at while somebody waits for it
    number INTEGER PRIMARY KEY AUTOINCREMENT,
    job    TEXT NOT NULL REFERENCES bots(job) ON DELETE CASCADE,
    person INTEGER NOT NULL
);
CREATE TABLE IF NOT EXISTS bot_switches (
    job  TEXT NOT NULL REFERENCES bots(job) ON DELETE CASCADE,
    kind TEXT NOT NULL,                      -- a word of `desk.KINDS`
    "on" INTEGER NOT NULL,
    PRIMARY KEY (job, kind)
);
CREATE TABLE IF NOT EXISTS bot_outages (     -- each that was told and is not over (`bot.outages`)
    job    TEXT NOT NULL REFERENCES bots(job) ON DELETE CASCADE,
    client TEXT NOT NULL,                    -- the pairing under which it was told
    what   TEXT NOT NULL,                    -- "Nothing", "No picture" or "No sound"
    since  REAL NOT NULL,
    PRIMARY KEY (job, client)
);
CREATE TABLE IF NOT EXISTS bot_chats (       -- who has the chat of a meeting open (`bot.meeting`)
    job    TEXT NOT NULL REFERENCES bots(job) ON DELETE CASCADE,
    person INTEGER NOT NULL,
    client TEXT NOT NULL,                    -- the pairing of the computer whose call it is
    since  INTEGER NOT NULL,                 -- when that call began
    used   REAL NOT NULL,                    -- when the person last wrote something there
    PRIMARY KEY (job, person)
);
"""

TAKES = """
CREATE TRIGGER IF NOT EXISTS deletions_take_bot_words AFTER INSERT ON deletions BEGIN
    DELETE FROM bot_words WHERE message IN
        (SELECT number FROM bot_messages WHERE job = NEW.job AND kind != 'recording');
END
"""
"""Has every deletion of a job take the words of the messages that still wait there. Nobody can say
of which stretch they were made. That nothing is recorded is said of no recording, and stays."""


class Kind(NamedTuple):
    """A kind of message, with its switch in Settings."""

    words: str
    """On its button there."""

    on: bool = True
    """Whether it is sent where nobody has turned the switch."""


KINDS = {
    "recording": Kind("Nothing is recorded"),
    "meetings": Kind("A meeting began or ended"),
    "name": Kind("Somebody said your name"),
    "soon": Kind("A meeting is about to begin"),
    "prepare": Kind("A meeting can be prepared"),
    "replies": Kind("A reply waits for you"),
    "asks": Kind("Your agent asks or did something"),
    "day": Kind("The record of the day", on=False),
}
"""The kinds of message that a part can tell."""

PEOPLE = "people"
"""The kind of the bot's own messages about its people, which has no switch: who wrote to it, what
somebody was made, and what somebody waited for and did not get."""

LASTS = 3600.0
"""For how many seconds a message is sent that says nothing of when it is too late."""

APART = 1.0
"""Seconds between two messages to one person, which is what Telegram asks of a bot."""

PATIENCE = 900.0
"""For how many seconds an answer waits for a network that is away. Later nobody waits for it."""

PAUSES = (1.0, 30.0)
"""The first and the longest pause in seconds before a request is tried again."""

AT_ONCE = 8
"""How many pieces of work a bot does at the same time (`Desk.later`)."""

Shown = Screen | Callable[[], Screen | None]
"""What is shown: a screen, or a function that gives it, for words that can be deleted while the
message waits."""

log = logging.getLogger("jobos.server.bot")


def install(connection: sqlite3.Connection) -> None:
    """Create the tables in the file that `connection` has open, and the trigger on its deletions.
    Safe to run again."""
    # The trigger is no part of `TABLES`, because it has a semicolon within.
    for statement in (*filter(None, map(str.strip, TABLES.split(";"))), TAKES):
        connection.execute(statement)


class Told(NamedTuple):
    """A message that waits."""

    number: int
    kind: str
    part: str
    least: str
    quiet: bool
    made_at: float
    screen: Screen


class Asked(NamedTuple):
    """A question that somebody is to answer with their next message."""

    part: str
    what: str
    message: int
    least: str
    late: bool


class Outbox:
    """What the bots are still to say, over the server's records."""

    def __init__(self, store):
        self._store = store

    def add(self, job: str, kind: str, key: str, part: str, least: str, quiet: bool,
            until: float | None, screen: Screen, only: int | None = None) -> bool:
        """Have a message wait. False where one with this key was there before. The words of one
        whose kind is switched off are not kept, so nothing old comes when it is switched on."""
        now = self._store.clock()
        with self._store.transaction() as db:
            is_on = self.is_on(job, kind)
            made = db.execute(
                "INSERT OR IGNORE INTO bot_messages (job, kind, key, part, least, only, quiet, "
                "made_at, until) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (job, kind, key, part, least, only, quiet, now,
                 now + LASTS if until is None else until))
            if made.rowcount and is_on:
                db.execute("INSERT INTO bot_words (message, screen) VALUES (?, ?)",
                           (made.lastrowid, _kept(screen)))
            return bool(made.rowcount)

    def waiting(self, job: str, person: int, since: float) -> list[Told]:
        """What waits for somebody who is on the bot since then, in the order in which it was told.
        What was told before they came is not for them."""
        rows = self._store._all(
            "SELECT number, kind, part, least, quiet, made_at, screen FROM bot_messages "
            "JOIN bot_words ON message = number WHERE job = ? AND done_at IS NULL AND until > ? "
            "AND made_at >= ? AND COALESCE(only, ?) = ? AND NOT EXISTS (SELECT 1 FROM bot_sent "
            "WHERE message = number AND person = ?) ORDER BY number",
            (job, self._store.clock(), since, person, person, person))
        return [Told(*row[:4], bool(row[4]), row[5], _read(row[6])) for row in rows]

    def begin(self, message: int, person: int) -> bool:
        """A message is on its way to somebody from now on, and does not wait for them any more.
        False where its words went since they were read, as with a deletion. It is sent to nobody
        then."""
        with self._store.transaction() as db:
            if not db.execute("SELECT 1 FROM bot_words WHERE message = ?", (message,)).fetchone():
                return False
            db.execute("INSERT INTO bot_sent VALUES (?, ?)", (message, person))
            return True

    def never_left(self, message: int, person: int) -> None:
        """It has surely not arrived, so it waits for them again."""
        with self._store.transaction() as db:
            db.execute("DELETE FROM bot_sent WHERE message = ? AND person = ?", (message, person))

    def settle(self, job: str, people: list[tuple[Person, float]]) -> None:
        """Be done with each message whose time is over or that nobody is left for, and take its
        words away. `people` is who gets something now, each with the time since when."""
        now = self._store.clock()
        with self._store.transaction() as db:
            for number, least, only, made_at, until in db.execute(
                    "SELECT number, least, only, made_at, until FROM bot_messages WHERE job = ? "
                    "AND done_at IS NULL", (job,)).fetchall():
                has = {person for person, in db.execute(
                    "SELECT person FROM bot_sent WHERE message = ?", (number,))}
                if until > now and any(person.may(least) and only in (None, person.number)
                                       and since <= made_at and person.number not in has
                                       for person, since in people):
                    continue
                self._done(db, number, now)

    def withdraw(self, job: str, kind: str, key: str) -> None:
        """Be done with a message, whoever has it. It keeps its key and is not told again."""
        with self._store.transaction() as db:
            for number, in db.execute("SELECT number FROM bot_messages WHERE job = ? AND kind = ? "
                                      "AND key = ? AND done_at IS NULL",
                                      (job, kind, key)).fetchall():
                self._done(db, number, self._store.clock())

    @staticmethod
    def _done(db: sqlite3.Connection, number: int, now: float) -> None:
        db.execute("UPDATE bot_messages SET done_at = ? WHERE number = ?", (now, number))
        db.execute("DELETE FROM bot_words WHERE message = ?", (number,))
        db.execute("DELETE FROM bot_sent WHERE message = ?", (number,))

    # The work that somebody waits for

    def at_work(self, job: str, person: int) -> int:
        """Somebody waits for work from now on. Returns its number, for `done`."""
        with self._store.transaction() as db:
            return db.execute("INSERT INTO bot_work (job, person) VALUES (?, ?)",
                              (job, person)).lastrowid

    def done(self, work: int) -> None:
        with self._store.transaction() as db:
            db.execute("DELETE FROM bot_work WHERE number = ?", (work,))

    def cut_off(self, job: str, screen: Screen) -> None:
        """Tell whoever waits for work of a server that ended before it was done. Each gets `screen`
        once, whatever number of things they wait for."""
        for person, work in self._store._all("SELECT person, MAX(number) FROM bot_work "
                                             "WHERE job = ? GROUP BY person", (job,)):
            self.add(job, PEOPLE, f"cut off {work}", MENU.of, "maintenance", False, None, screen,
                     person)
            with self._store.transaction() as db:
                db.execute("DELETE FROM bot_work WHERE job = ? AND person = ? AND number <= ?",
                           (job, person, work))

    # The switches of the kinds

    def reaches(self, job: str, kind: str, least: str) -> bool:
        """Whether a message of this kind gets to anybody now: the job has a bot, the switch is on,
        and somebody of at least that role has not blocked it."""
        return self.is_on(job, kind) and any(
            not person.blocked for person in self._store.people.all(job, least))

    def is_on(self, job: str, kind: str) -> bool:
        if kind == PEOPLE:
            return True
        row = self._store._one('SELECT "on" FROM bot_switches WHERE job = ? AND kind = ?',
                               (job, kind))
        return bool(row[0]) if row else KINDS[kind].on

    def turn(self, job: str, kind: str, on: bool, way: str = "command") -> None:
        """Turn the switch of a kind. What waits of one that is switched off is not sent. `way` is
        that of the line in the record of changes."""
        with self._store.transaction() as db:
            if on == self.is_on(job, kind):
                return
            db.execute("INSERT OR REPLACE INTO bot_switches VALUES (?, ?, ?)", (job, kind, on))
            changes.made(db, self._store.clock(), way, "bot_tells" if on else "bot_tells_not", job,
                         KINDS[kind].words)
            for number, in [] if on else db.execute(
                    "SELECT number FROM bot_messages WHERE job = ? AND kind = ? AND done_at IS "
                    "NULL", (job, kind)).fetchall():
                self._done(db, number, self._store.clock())

    # The questions that wait for an answer

    def ask(self, job: str, person: int, part: str, what: str, message: int, least: str,
            seconds: float, yields: bool = False) -> None:
        """Wait for an answer of somebody, and for no other of theirs. One that `yields` does not
        take the place of a question that is there already, also where its time is over: what they
        write to that one late is still not for this one (`asked`)."""
        now = self._store.clock()
        with self._store.transaction() as db:
            if yields and db.execute("SELECT 1 FROM bot_asked WHERE job = ? AND person = ? "
                                     "AND until > ?", (job, person, now - LASTS)).fetchone():
                return
            db.execute("INSERT OR REPLACE INTO bot_asked VALUES (?, ?, ?, ?, ?, ?, ?)",
                       (job, person, part, what, message, least, now + seconds))

    def asked(self, job: str, person: int) -> Asked | None:
        """Take the question that waits for somebody, so that none does then. One whose time was
        over an hour ago is forgotten: what they write now has nothing to do with it."""
        with self._store.transaction() as db:
            row = db.execute("SELECT part, what, message, least, until FROM bot_asked "
                             "WHERE job = ? AND person = ?", (job, person)).fetchone()
            db.execute("DELETE FROM bot_asked WHERE job = ? AND person = ?", (job, person))
        late = self._store.clock() - row[4] if row else 0.0
        return Asked(*row[:4], late > 0) if row and late < LASTS else None


class Line:
    """The way out of the bot of one job, for several threads at once."""

    def __init__(self, job: str, store, telegram: Telegram, features: dict[str, Feature],
                 stop: threading.Event | None = None):
        self.job = job
        self.store = store
        self.telegram = telegram
        self.features = features
        self.stop = stop or threading.Event()
        self.woken = threading.Event()          # something was told
        self.through = threading.Event()        # Telegram took a request, or the bot is ended
        self._lock = threading.Lock()
        self._turns: dict[int, threading.RLock] = {}
        self._next: dict[int, float] = {}       # from when on each person gets the next message
        self._rest = 0.0                        # until when Telegram wants nothing of this bot
        self._at_once = threading.Semaphore(AT_ONCE)
        self._threads: set[threading.Thread] = set()    # at a press or at work
        self._waited: dict[threading.Thread, int] = {}  # those that somebody waits for

    # To whom

    def may(self, person: Person) -> Callable[[str, str], bool]:
        """What tells of a button, by its part and its data, whether this person may press it."""
        def answer(part: str, data: str) -> bool:
            feature = self.features.get(part)
            return feature is not None and person.may(feature.needs(data))
        return answer

    def reached(self, who: int, least: str) -> Person | None:
        """Somebody as the list has them now, None where they get nothing of this kind: they were
        taken out, have another role by now, or have blocked the bot."""
        person = self.store.people.person(self.job, who)
        return person if person and person.may(least) and not person.blocked else None

    # What is told

    def deliver(self) -> bool:
        """Send what waits, to each person in the order in which it was told. False where something
        is left, because Telegram is not to be reached or wants a rest."""
        whole = True
        for person in self.store.people.all(self.job):
            if not person.blocked:
                with self._turn(person.number):
                    try:
                        self._deliver_to(person.number)
                    except TelegramError:
                        whole = False
        people = [(person, self.store.people.since(self.job, person.number))
                  for person in self.store.people.all(self.job) if not person.blocked]
        self.store.outbox.settle(self.job, people)
        return whole

    def _deliver_to(self, who: int) -> None:
        """Send somebody what waits for them. The caller has their turn. Raises `TelegramError`
        where something is left that can be sent later, and the ones after it are left with it."""
        outbox = self.store.outbox
        for told in outbox.waiting(self.job, who, self.store.people.since(self.job, who)):
            if self._rest > time.monotonic() or not self._wait(who):
                raise TelegramError(429, "it is to be sent later")
            person = self.reached(who, told.least)
            if person is None or not outbox.begin(told.number, who):
                continue
            try:
                self._send(person, told.part, told.screen, told.quiet)
            except TelegramError as error:
                if _never_left(error):
                    outbox.never_left(told.number, who)
                    raise
                if error.status == 403:
                    self.store.people.blocked(self.job, who)
                    return
                log.warning("a message of the bot of %s (%s) is not sent again: %s", self.job,
                            told.kind, error)

    # What is shown

    def show(self, part: str, who: int, screen: Shown, on: int | None, least: str,
             until: float | None = None, lost: Screen | None = None) -> int | None:
        """Send somebody a screen, or have it take the place of the message `on`. Returns the number
        of the message that has its buttons, and None where they did not get it.

        A function in the place of the screen is asked for it right before it is sent, after every
        wait. It gives None where nothing is to be sent any more, and no keys.

        It waits for a network that is away for `PATIENCE` seconds. After that the screen is gone,
        and they get `lost` in its place if the network is back within a day. With `until`, a
        moment of `time.monotonic`, it gives up then, whatever it waited for. What may have arrived
        is not sent again."""
        last, pause = time.monotonic() + PATIENCE, PAUSES[0]
        is_new = on is None or isinstance(screen, Screen) and screen.keys is not None
        with self._turn(who):
            while (person := self.reached(who, least)) and self._wait(who, is_new):
                try:
                    if is_new:
                        self._deliver_to(who)       # what was told before this comes before it
                        self._wait(who)
                    if until is not None and time.monotonic() > until:
                        return None
                    person = self.reached(who, least)       # as they are now, after every wait
                    says = screen if isinstance(screen, Screen) else screen()
                    return self._send(person, part, says, on=None if is_new else on) \
                        if person and says else None
                except TelegramError as error:
                    if error.status == 403:
                        self.store.people.blocked(self.job, who)
                        return None
                    if not _never_left(error):
                        log.warning("the bot of %s could not show something: %s", self.job, error)
                        if not error.maybe:
                            self._refused(person)
                        return None
                    if time.monotonic() + pause > last:
                        if lost:
                            self.store.outbox.add(
                                self.job, PEOPLE, f"lost {secrets.token_hex(8)}", part, least,
                                False, self.store.clock() + 86400.0, lost, who)
                        return None
                    if self.stop.wait(pause):
                        return None
                    pause = min(2 * pause, PAUSES[1])
        return None

    def _refused(self, person: Person) -> None:
        """Say that Telegram took something not, so that whoever asked for it does not wait. The
        caller has their turn."""
        if self._wait(person.number):
            with contextlib.suppress(TelegramError):
                self._send(person, MENU.of, NOT_TAKEN)

    def answer(self, press: str, text: str = "") -> None:
        """Answer a press with a short notice, or with nothing, which stops the wheel on the button.
        A press that waited for too long takes no answer any more, and nobody is told that."""
        try:
            self.telegram.call("answerCallbackQuery", callback_query_id=press,
                               **({"text": text if len(text) <= 200 else text[:199] + "…"}
                                  if text else {}))
        except TelegramError as error:
            if error.status != 400:
                log.info("a press in the bot of %s could not be answered: %s", self.job, error)

    # One request after the other

    def _turn(self, who: int) -> threading.RLock:
        with self._lock:
            return self._turns.setdefault(who, threading.RLock())

    def _wait(self, who: int, is_new: bool = True) -> bool:
        """Wait until Telegram takes something for this person, and `is_new` says whether that is a
        new message. False where the bot ends before that."""
        until = max(self._rest, self._next.get(who, 0.0) if is_new else 0.0)
        left = until - time.monotonic()
        return not (self.stop.wait(left) if left > 0 else self.stop.is_set())

    def _send(self, person: Person, part: str, screen: Screen, quiet: bool = False,
              on: int | None = None) -> int:
        """Send a screen, in as many messages as it takes, and return the number of the last. Raises
        `TelegramError` for the first of them, and for a later one where it is of no use to wait and
        send that one again: the error says then that something has arrived."""
        number, until = on, None
        for fields in written(screen, part, self.may(person)):
            fields["link_preview_options"] = {"is_disabled": True}
            sound = {"disable_notification": True} if quiet else {}
            if until is not None:
                self._wait(person.number)
            while until is not None or on is None or not self._change(person.number, on, fields):
                try:
                    number = self._call("sendMessage", chat_id=person.number, **fields,
                                        **sound)["message_id"]
                    self._next[person.number] = time.monotonic() + APART
                    break
                except TelegramError as error:
                    if until is None or error.status == 403:
                        raise
                    if not _never_left(error) or time.monotonic() > until \
                            or self.stop.wait(PAUSES[0]) or not self._wait(person.number):
                        raise TelegramError(0, error.said, maybe=True) from None
            until = until or time.monotonic() + PATIENCE
        return number

    def _change(self, who: int, message: int, fields: dict) -> bool:
        """Give a message other words and buttons. False where it cannot be changed, as one that the
        person has deleted. One that has them already is well, so a change of which nobody can say
        whether it was made can be made again, and the error says so."""
        try:
            self._call("editMessageText", chat_id=who, message_id=message, **fields)
        except TelegramError as error:
            if error.maybe:
                raise TelegramError(0, error.said) from None
            if error.status != 400:
                raise
            return "not modified" in error.said
        return True

    def _call(self, method: str, **fields):
        try:
            took = self.telegram.call(method, **fields)
            self.through.set()
            return took
        except TelegramError as error:
            if error.status == 429:
                self._rest = time.monotonic() + max(1.0, error.retry_after)
            raise

    # Threads

    def begin(self, work: Callable[[], object], what: str) -> threading.Thread:
        """Do `work` in a thread of its own, which the end of the bot waits for a moment for."""
        def run() -> None:
            try:
                attempted(work, f"the bot of {self.job}")
            finally:
                with self._lock:
                    self._threads.discard(thread)
                    waited = self._waited.pop(thread, None)
                # What was done after the end of the bot was shown to nobody, and they are told.
                if waited is not None and not self.stop.is_set():
                    self.store.outbox.done(waited)

        thread = threading.Thread(target=run, name=f"jobos-bot-{self.job}-{what}", daemon=True)
        with self._lock:
            self._threads.add(thread)
        thread.start()
        return thread

    def waits(self, who: int, thread: threading.Thread) -> None:
        """Somebody waits for what a thread of `begin` does. Where the server ends before that is
        done, they are told so when it is back."""
        work = self.store.outbox.at_work(self.job, who)
        with self._lock:
            if thread in self._threads:
                self._waited[thread] = work
                return
        self.store.outbox.done(work)

    def join(self, seconds: float) -> None:
        """Wait for those threads, `seconds` at most for all of them together."""
        until = time.monotonic() + seconds
        with self._lock:
            threads = list(self._threads)
        for thread in threads:
            thread.join(max(0.0, until - time.monotonic()))

    def later(self, work: Callable[[], object], who: int | None = None) -> None:
        """Do what takes longer, `AT_ONCE` pieces of it at the same time."""
        thread = self.begin(lambda: self._worked(work), "work")
        if who is not None:
            self.waits(who, thread)

    def _worked(self, work: Callable[[], object]) -> None:
        with self._at_once:
            if not self.stop.is_set():
                attempted(work, f"work of the bot of {self.job}")


class Desk:
    """What the bot of a job gives the part `part`."""

    def __init__(self, line: Line, part: str):
        self._line = line
        self._part = part

    @property
    def job(self) -> str:
        return self._line.job

    @property
    def store(self):
        """The server's records."""
        return self._line.store

    def wake(self) -> None:
        """Send at once what was put into the outbox beside `tell`."""
        self._line.woken.set()

    @property
    def since(self) -> float:
        """When the bot was connected. What happened before is not told."""
        bot = self._line.store.people.bot(self.job)
        return bot.connected_at if bot else float("inf")

    def people(self, least: str = "subscriber") -> list[Person]:
        """Who has at least the role `least` now. Nobody keeps this list: whoever is written to is
        looked up anew then."""
        return self._line.store.people.all(self.job, least)

    def tell(self, kind: str, key: str, screen: Screen, least: str = "subscriber",
             until: float | None = None, quiet: bool = False) -> bool:
        """Send a message to everybody of at least the role `least`, whoever that is when it goes
        out. Returns at once, and whether it is new: `key` makes it one message of its kind, however
        often it is told. `until` is the moment at which it is too late for it, and after which
        nobody gets it. It is an hour from now where none is given. `quiet` sends it without a
        sound. Each kind that a part tells stands in its `Feature.tells`, and an admin can switch it
        off."""
        if kind not in self._line.features[self._part].tells:
            raise ValueError(f"the part {self._part} does not name {kind!r} in its `tells`")
        if not reaches("owner", least):
            raise ValueError(f"there is no role {least!r}")
        written(screen, self._part, lambda part, data: True)       # refused here and not later
        new = self._line.store.outbox.add(self.job, kind, key, self._part, least, quiet, until,
                                          screen)
        if new:
            self._line.woken.set()
        return new

    def withdraw(self, kind: str, key: str) -> None:
        """Send a message that was told to nobody who has not got it yet, because it is not so any
        more."""
        self._line.store.outbox.withdraw(self.job, kind, key)

    def show(self, who: Person | int, screen: Shown, on: int | None = None,
             least: str = "subscriber", until: float | None = None,
             lost: Screen | None = None) -> int | None:
        """Send one person a message, or have it take the place of the message `on`. Returns its
        number for the next `on`, or None where they did not get it: they are not of the role
        `least` any more, have blocked the bot, or the network was away for too long. `until` is the
        moment of `time.monotonic` after which it is too late for it. `lost` is for what nobody can
        look up again: where the network was away for too long, they are told it within a day. It
        waits for its turn, so what is shown from outside of a press is shown in `later`."""
        return self._line.show(self._part, _number(who), screen, on, least, until, lost)

    def ask(self, who: Person | int, what: str, words: Screen | str, seconds: float = 300,
            on: int | None = None, least: str = "subscriber", yields: bool = False,
            lost: Screen | None = None) -> int | None:
        """Ask one person something, as `show` does it, with a button to cancel. Their next message
        is the answer. It goes to `Feature.said` with `what` in `Press.what`: a word or a number by
        which the part knows what it had asked, and none of the words of a recording. One that comes
        after `seconds` is too late, and they are told so.

        `yields` is for what may be answered and need not be, such as an answer of the agent from
        which the person can go on. It has no button to cancel. Where another question was put to
        them before and they have not answered it, their next message is for that one, whichever
        message is the last in the chat."""
        screen = Screen((words,)) if isinstance(words, str) else words
        if not yields:
            screen = screen._replace(rows=(*screen.rows, (CANCEL,)))
        number = self.show(who, screen, on, least, lost=lost)
        if number is not None:
            self._line.store.outbox.ask(self.job, _number(who), self._part, what, number, least,
                                        seconds, yields)
        return number

    def canceled(self, who: Person | int) -> None:
        """Wait for no answer of this person any more."""
        self._line.store.outbox.asked(self.job, _number(who))

    def later(self, work: Callable[[], object], who: Person | int | None = None) -> None:
        """Have `work` done in a thread of the bot. What it raises goes to the log without its
        words, and nobody is told of it, so a part catches what it can say something about. `who` is
        the person who waits for it, as after a press: where the server ends before it is done, they
        are told so when it is back."""
        self._line.later(work, None if who is None else _number(who))


CANCEL = Button("Cancel", "cancel", of=MENU.of)
"""Ends a question, under its words."""

NOT_TAKEN = Screen(("Telegram did not take what was to be shown here. The server's log says why.",),
                   ((MENU,),))


def attempted(work: Callable[[], object], name: str) -> object:
    """What `work` returns, None where it raises something. The log gets the kind of the error and
    the lines of code that it came through. It does not get its words, which can be those of a
    recording or of a person."""
    try:
        return work()
    except Exception as error:
        raised(error, name)
        return None


def raised(error: Exception, name: str) -> None:
    log.error("%s failed with %s, raised at:\n%s", name, type(error).__name__,
              "".join(traceback.format_tb(error.__traceback__)).rstrip())


def _never_left(error: TelegramError) -> bool:
    """Whether a request has surely done nothing and can be made again: Telegram was not reached, or
    wants less of them."""
    return error.status == 429 or not error.status and not error.maybe


def _number(who: Person | int) -> int:
    return who.number if isinstance(who, Person) else who


_MARKS = {"bold": Bold, "exact": Exact, "plain": str}


def _kept(screen: Screen) -> str:
    """A screen as the records have it."""
    marks = {Bold: "bold", Exact: "exact"}
    return json.dumps({"parts": [[marks.get(type(part), "plain"), str(part)]
                                 for part in screen.parts],
                       "rows": screen.rows, "keys": screen.keys})


def _read(kept: str) -> Screen:
    found = json.loads(kept)
    return Screen(tuple(_MARKS[mark](text) for mark, text in found["parts"]),
                  tuple(tuple(Button(*button) for button in row) for row in found["rows"]),
                  None if found["keys"] is None else tuple(map(tuple, found["keys"])))
