"""When a conversation of the person's work chats is looked at by their agent.

A *look* is one run of an agent over one conversation. It is given what was asked there and stores
what comes of it, such as a reply that the person can send (`jobos.server.drafts`). Every look costs
the person money, and what sets it off was written by somebody else. So the server alone says when
one is due, and the rule stands in one function (`standing`). It answers with a word and not with
yes or no, and each word has a sentence (`SENTENCES`): the person can always read why nothing was
drafted, and nobody has to guess it.

The rule holds a look back in four ways.

- **What was asked is left to settle.** Nothing is looked at while somebody may still be writing,
  or while the person is in that chat themselves.
- **The person is there.** Nothing is looked at by itself while no computer of the job records. A
  reply from the middle of the night would be older than the talk that went on after it.
- **The number is bounded.** One conversation has a few looks a day and the job has a number that
  the person sets, so whoever writes to them can cost them no more than that.
- **Nothing old is looked at.** What was filed before an agent asked for work for the first time
  stays as it is, so that a list which was there already costs nothing on the day that the replies
  are switched on.

What the person asks for themselves waits for an agent and for its turn, and for nothing else.

An agent asks for work several times a minute (`Looks.next`), and one that is due is handed out to
the one who asks and to nobody else. All tasks of its conversation that are due go into it, so three
messages in a row cost one look. They are `working` from then on, and the reader reads that chat
before others. One transaction asks the rule, chooses and notes, so two who ask at the same moment
never get the same look, also from two processes.

The table `looks` has a row for each look. It holds numbers and times, and no word of anybody. When
an agent last asked is kept beside the form of the records (`meta`), because a command opens the
records itself and has to say as well that no agent asks.
"""

from __future__ import annotations

import json
import logging
import re
import sqlite3
from dataclasses import dataclass

from jobos import ring
from jobos.server import clock

TABLES = """
CREATE TABLE IF NOT EXISTS looks (
    id           INTEGER PRIMARY KEY AUTOINCREMENT,
    job          TEXT NOT NULL,
    source       TEXT NOT NULL,
    conversation TEXT NOT NULL,
    tasks        TEXT NOT NULL,              -- the numbers of its tasks, as JSON
    why          TEXT NOT NULL,              -- rule, asked (by the person) or chat (written in one)
    asked_at     REAL NOT NULL,              -- when it was first handed out, or was asked for
    seen         TEXT NOT NULL DEFAULT '',   -- the conversation as whoever writes was given it
    went_on      INTEGER NOT NULL DEFAULT 0, -- how often it was refused because the talk went on
    tries        INTEGER NOT NULL DEFAULT 0, -- how often it was handed out
    began        REAL,                       -- when the try that is at work began, else NULL
    ended        REAL,
    how          TEXT,                       -- stored, given_up or overtaken, else NULL
    refused      TEXT NOT NULL DEFAULT '',   -- the word of the last refusal of a result
    told_at      REAL,                       -- when its message was given to an agent or the icon
    told         TEXT,                       -- NULL until then, else given, sent, failed or here
    tells        INTEGER NOT NULL DEFAULT 0  -- how often the message was given out
);
CREATE INDEX IF NOT EXISTS looks_by_job ON looks (job, asked_at);
CREATE INDEX IF NOT EXISTS looks_that_go_on ON looks (job) WHERE how IS NULL;
"""

MOST = 20
"""How many looks a job has a day where the person has set no number."""

NOTED_SECONDS = 60
"""How many seconds lie between two questions of an agent that are written down. It asks more often,
and the rule wants to know it to the minute."""

_WHY = re.compile(r"[\w .-]{1,40}")
"""What a program ended with, as the log may have it."""

log = logging.getLogger("jobos.server")


@dataclass(frozen=True)
class Numbers:
    """The numbers of the rule, each a guess that a trial can put right. A script that asks what
    another one would have done gives `standing` an object of its own."""

    settled: int = 60
    """For how many seconds after the newest message of the others somebody may still be writing.
    People ask one thing in several messages, and each look at half of it is paid for twice."""

    longest: int = 300
    """How many seconds the oldest message that waits is held back by newer ones at the most: a
    group can go on without a pause."""

    live: int = 600
    """For how many seconds the person is in a chat after they wrote there."""

    there: int = 1800
    """For how many seconds after the end of the last recording the person is there. A recording is
    five minutes long, so this is six of them."""

    recent: int = 72 * 3600
    """For how many seconds after it was filed a task is looked at by itself."""

    asked: int = 120
    """For how many seconds after its last question an agent counts as one that asks for work. It
    asks three times a minute."""

    each: int = 6
    """How many looks one conversation has a day."""

    at_once: int = 2
    """How many looks of one job are at work side by side."""

    tries: int = 2
    """How often a look is handed out. Every try is a run of a model."""

    try_seconds: int = 600
    """How many seconds a look is left to the one who got it."""


NUMBERS = Numbers()

SENTENCES = {
    "asked": "It is looked at next, as you asked.",
    "old": "Older than three days, or from before your agent drafted replies.",
    "tried": "Your agent looked twice and stored nothing.",
    "writing": "Somebody may still be writing.",
    "live": "You are in this chat yourself.",
    "away": "You are away. It is looked at when you are back.",
    "enough": "This chat has had six looks today.",
    "limit": "The {most} looks of today are used.",
    "nobody": "No agent asks for work{since}. Replies are drafted while Hermes's gateway runs.",
    "busy": "It waits for its turn.",
    "due": "It is looked at next.",
}
"""What the person reads of each word of the rule, in the order of its rows. `sentence` fills in
what two of them leave open."""

NEVER = "Your agent looks at nothing by itself, as you have set it."
ONE = "The one look of today is used."
"""What stands in the place of the sentence for `limit` where the number of the day is 0 or 1."""


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


def sentence(word: str, most: int = 0, since: str = "") -> str:
    """The sentence for a word of the rule. `most` is the number of looks that the job has a day,
    and `since` the time at which an agent asked for work last, as the person reads it, or empty
    where none ever did."""
    if word == "limit" and most < 2:
        return ONE if most else NEVER
    return SENTENCES[word].format(most=most, since=f" since {since}" if since else "")


def standing(task: dict, chat: dict, job: dict, now: float, numbers: Numbers = NUMBERS) -> str:
    """How things stand with a look at a task that nobody has looked at, at the moment `now`: the
    word of the first row of the rule that fits. Moments are seconds by the server's clock, and None
    where there was none.

    `task` has

    - `asked`, whether the person asked for a look at it;
    - `filed`, when it was filed;
    - `tries`, how many tries stored nothing for it.

    `chat` has of its conversation

    - `theirs`, when the newest message of the others came, and `waits`, when the oldest came that
      waits;
    - `own`, when the person last wrote there;
    - `looks`, how many it has had today, and `busy`, whether one is at work.

    `job` has

    - `there`, when the last picture of one of its computers ended;
    - `asked`, when an agent last asked for work, and `since`, when one did for the first time;
    - `looks`, how many it has had today, `most`, how many it has a day, and `busy`, how many are at
      work.

    What the person asked for is held up by the two rows alone that say that nobody can take it now.
    """
    if task["asked"]:
        return _held_up(chat, job, now, numbers) or "asked"
    if _old(task, job, now, numbers):
        return "old"
    if task["tries"] >= numbers.tries:
        return "tried"
    if (_less(chat["theirs"], now, numbers.settled)
            and _less(chat["waits"], now, numbers.longest)):
        return "writing"
    if _less(chat["own"], now, numbers.live):
        return "live"
    if not _within(job["there"], now, numbers.there):
        return "away"
    if chat["looks"] >= numbers.each:
        return "enough"
    if job["looks"] >= job["most"]:
        return "limit"
    return _held_up(chat, job, now, numbers) or "due"


def _old(task: dict, job: dict, now: float, numbers: Numbers) -> bool:
    """Whether a task waits too long already, or was there when an agent asked for work for the
    first time."""
    return (job["since"] is None or task["filed"] <= job["since"]
            or now - task["filed"] > numbers.recent)


def _held_up(chat: dict, job: dict, now: float, numbers: Numbers) -> str | None:
    """Why nobody can take a look now: no agent asks for work, or others are at work."""
    if not _within(job["asked"], now, numbers.asked):
        return "nobody"
    if job["busy"] >= numbers.at_once or chat["busy"]:
        return "busy"
    return None


# A moment can lie ahead, where the server's clock was put back or is behind that of an application.
# What lies further ahead than it could lie back says nothing, and nobody knows until the next time.

def _less(moment: float | None, now: float, seconds: float) -> bool:
    """Whether something was less than so many seconds ago."""
    return moment is not None and abs(now - moment) < seconds


def _within(moment: float | None, now: float, seconds: float) -> bool:
    """Whether something was at most so many seconds ago."""
    return moment is not None and abs(now - moment) <= seconds


def _to_tell(store, job: str, now: float) -> dict | None:
    """What an agent is to send to the person now: `text`, and in `looks` the numbers of the looks
    that it is about, with whatever else whoever sends it has to know. None where there is nothing.
    It writes nothing. No part of this server has a text for the person yet."""
    return None


def _came(sent: float, filed: float | None) -> float:
    """When a message came: when it was sent by the application's clock, in milliseconds, and at the
    latest when it was filed. The application's clock can be ahead of the server's."""
    return sent / 1000 if filed is None else min(sent / 1000, filed)


class Looks:
    """The looks of one server. `store` is its records, whose connection and lock everything here
    goes over, and `numbers` those of the rule."""

    def __init__(self, store, numbers: Numbers = NUMBERS):
        self._store = store
        self.numbers = numbers

    # Handing out

    def next(self, job: str, tells: bool, now: float) -> dict:
        """What an agent that asks for work is to do now, each None where there is nothing: `look`,
        the number of the look that is handed out to it, and `tell`, what it is to send to the
        person, as `_to_tell` gives it. `tells` says that it has a place to which it can send
        something, and `tell` is None for one that has none.

        The conversations come in the order in which they have waited. A look that is handed out
        now counts as one at work when the message is chosen, because a message waits for those.

        The question itself is noted. The first one of a job says from when on its tasks are looked
        at, so it hands out nothing that was there before."""
        with self._store.transaction() as db:
            asked = self._note(db, job, tells, now)
            look = self._hand_out(db, job, now, asked)
            tell = _to_tell(self._store, job, now) if tells else None
            for told in tell["looks"] if tell else ():
                db.execute("UPDATE looks SET told = 'given', told_at = ?, tells = tells + 1 "
                           "WHERE job = ? AND id = ?", (now, job, told))
        return {"look": look, "tell": tell}

    def _note(self, db, job: str, tells: bool, now: float) -> dict:
        """Note that an agent asks for work. -> what `_questions` gives, with this question. When
        one asked that can send something is kept by itself, so that another agent beside it which
        cannot does not take its place."""
        asked = self._questions(db, job)
        if not _less(asked["at"], now, NOTED_SECONDS) \
                or tells and not _less(asked["tells"], now, NOTED_SECONDS):
            asked["tells"] = now if tells else asked["tells"]
            db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                       (f"looks_asked:{job}", json.dumps({"at": now, "tells": asked["tells"]})))
        if asked["since"] is None:
            db.execute("INSERT INTO meta (key, value) VALUES (?, ?)",
                       (f"looks_since:{job}", json.dumps(now)))
            asked["since"] = now
        return {**asked, "at": now}

    def _questions(self, db, job: str) -> dict:
        """When agents have asked for work in a job, each None where there was none: `at`, when one
        asked last, `tells`, when one did that can send something to the person, and `since`, when
        one asked for the first time. The first two are to the minute (`NOTED_SECONDS`)."""
        kept = {key.partition(":")[0]: json.loads(value) for key, value in db.execute(
            "SELECT key, value FROM meta WHERE key IN (?, ?)",
            (f"looks_asked:{job}", f"looks_since:{job}"))}
        return {"at": None, "tells": None, **kept.get("looks_asked", {}),
                "since": kept.get("looks_since")}

    def _hand_out(self, db, job: str, now: float, asked: dict) -> int | None:
        """Hand out the look whose turn it is, within the transaction `db`. -> its number, or None
        where none is due. `asked` is when agents asked for work, with the question that is
        answered here."""
        looks = self._today(db, job, now)
        whole = self._job(db, job, looks, now, asked)
        chats = {}
        for task in db.execute("SELECT * FROM tasks WHERE job = ? AND state = 'new' "
                               "AND part_of IS NULL ORDER BY message, id", (job,)):
            chats.setdefault((job, task["source"], task["conversation"]), []).append(task)
        fresh = {place: [task for task in tasks
                         if not _old({"filed": task["filed_at"]}, whole, now, self.numbers)]
                 for place, tasks in chats.items()}
        for place, tasks in sorted(((place, tasks) for place, tasks in fresh.items() if tasks),
                                   key=lambda one: _asked_at(one[1][0])):
            chat = self._chat(db, place, tasks, looks, now)
            due = [task for task in tasks
                   if standing({"asked": False, "filed": task["filed_at"], "tries": 0}, chat,
                               whole, now, self.numbers) == "due"]
            if due:
                return self._begin(db, place, due, now)
        return None

    def _begin(self, db, place: tuple, tasks: list, now: float) -> int:
        """Begin a look at these tasks of a conversation. -> its number."""
        for task in tasks:
            self._store.tasks.put(db, task["id"], "working", now)
        return db.execute(
            "INSERT INTO looks (job, source, conversation, tasks, why, asked_at, tries, began) "
            "VALUES (?, ?, ?, ?, 'rule', ?, 1, ?)",
            (*place, json.dumps([task["id"] for task in tasks]), now, now)).lastrowid

    # What the rule is asked with

    def _today(self, db, job: str, now: float) -> list[sqlite3.Row]:
        """The looks of the job that began today by its clock, and every one that goes on."""
        by = clock.of(self._store, job)
        midnight, _ = by.day(by.date(now))
        # Two questions, each with an index of its own: an agent asks this many times a minute.
        those = "SELECT *, asked_at >= ?2 AS today FROM looks WHERE job = ?1 AND"
        return db.execute(f"{those} asked_at >= ?2 UNION {those} how IS NULL ORDER BY id",
                          (job, midnight)).fetchall()

    @staticmethod
    def _counted(looks: list) -> int:
        """How many of these count for today. What an agent wrote in a chat with the person does
        not, and neither does a look that nobody was given yet."""
        return sum(look["today"] and look["why"] != "chat" and look["tries"] > 0
                   for look in looks)

    def _at_work(self, look, now: float) -> bool:
        """Whether somebody can be at work on a look: it goes on, and its try is not over."""
        return look["how"] is None and _less(look["began"], now, self.numbers.try_seconds)

    def _job(self, db, job: str, looks: list, now: float, asked: dict) -> dict:
        """What `standing` asks of a job."""
        return {"there": self._there(db, job, now), "asked": asked["at"], "since": asked["since"],
                "looks": self._counted(looks), "most": MOST,
                "busy": sum(self._at_work(look, now) for look in looks)}

    def _there(self, db, job: str, now: float) -> float | None:
        """When the last picture of a computer of the job ended, of those that the rule asks for,
        and at the latest when it arrived: the clock of a computer can be ahead."""
        since = int(now) - self.numbers.there - 2 * ring.PERIOD
        return max((min(ring.period_end(row["start"]) if row["ended"] is None else row["ended"],
                        row["received_at"]) for row in db.execute(
            "SELECT start, ended, received_at FROM segments WHERE job = ? AND track = ? "
            "AND start > ?", (job, ring.VIDEO, since))), default=None)

    def _chat(self, db, place: tuple, tasks: list, looks: list, now: float) -> dict:
        """What `standing` asks of a conversation in which these `tasks` wait, the oldest first."""
        theirs, own = (db.execute(
            "SELECT sent, (SELECT MIN(filed_at) FROM tasks t WHERE t.job = m.job "
            "AND t.source = m.source AND t.conversation = m.conversation AND t.message = m.id) "
            "AS filed FROM messages m WHERE job = ? AND source = ? AND conversation = ? "
            "AND own = ? ORDER BY id DESC LIMIT 1", (*place, whose)).fetchone()
            for whose in (0, 1))
        its = [look for look in looks if (look["job"], look["source"], look["conversation"])
               == place]
        return {"theirs": theirs and _came(theirs["sent"], theirs["filed"]),
                "waits": _asked_at(tasks[0]), "own": own and _came(own["sent"], None),
                "looks": self._counted(its), "busy": any(self._at_work(look, now) for look in its)}

    # What is reported

    def not_made(self, job: str, look: int) -> None:
        """Take back that a look was handed out, because who got it could not begin. That was no
        try, and what it was about waits again. A number that is none of a look of this job at work
        changes nothing: whoever reports it can do nothing about it."""
        with self._store.transaction() as db:
            now, row = self._store.clock(), self._row(db, job, look)
            if row is None or not self._at_work(row, now):
                return
            for task in self._left(db, row):
                self._store.tasks.put(db, task, "new", now)
            db.execute("DELETE FROM looks WHERE id = ?", (row["id"],))

    def told(self, job: str, looks: list[int], now: float, why: str | None = None) -> None:
        """Note what became of a message about these looks that was handed out: it was sent, or with
        `why` it was not, which is what the program ended with that was to send it. A look of which
        no message was handed out stays as it is, and one that is reported already."""
        with self._store.transaction() as db:
            given = [look for look in looks if self._row(db, job, look, "told = 'given'")]
            for look in given:
                db.execute("UPDATE looks SET told = ?, told_at = ? WHERE id = ?",
                           ("sent" if why is None else "failed", now, look))
        if given and why is not None:
            log.warning("the message about looks %s of %s was not sent: %s",
                        ", ".join(map(str, given)), job,
                        why if _WHY.fullmatch(why) else "something else")

    @staticmethod
    def _row(db, job: str, look: int, where: str = "1") -> sqlite3.Row | None:
        """The look of the job of that number, where `where` is true of it. A number can be one that
        the records could not even ask for."""
        if not 0 < look < 2 ** 62:
            return None
        return db.execute(f"SELECT * FROM looks WHERE job = ? AND id = ? AND {where}",
                          (job, look)).fetchone()

    @staticmethod
    def _left(db, look) -> list[int]:
        """The tasks of a look at work that it still has to settle. Whoever settled one of the
        others, or took it, has it in another state now."""
        numbers = json.loads(look["tasks"])
        return [row["id"] for row in db.execute(
            f"SELECT id FROM tasks WHERE id IN ({', '.join('?' * len(numbers))}) "
            "AND state = 'working' ORDER BY message, id", numbers)]


def _asked_at(task) -> float:
    """When the message of a task came."""
    return _came(int(task["message"]), task["filed_at"])
