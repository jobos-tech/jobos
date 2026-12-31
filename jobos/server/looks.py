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

A look goes on until something is stored for each of its tasks. It is left to the one who got it for
some minutes. After that it is handed out once more, as soon as the rule allows it, under its number
and with what was asked there meanwhile. After the last try it is given up, and the tasks that it
leaves are the person's: nobody else looks at them by itself. So a look ends in one of three ways,
which its row says in `how`:

    stored      something was stored for each task that was left to it
    given_up    its last try was over before that
    overtaken   no task was left to it before anything was stored

A task leaves its look when anybody else brings it somewhere (`Looks.moved`): the person answers it,
closes it, takes it or has it wait, its message is deleted, or an agent stores something for it in a
chat. What the look has to say of it afterward is refused, so that nothing goes over what the person
did.

A reply can be ready while its look goes on with another task. It then has a row beside that of the
look (`Looks.ahead`), so that the person is told of it at once and not at the end of the look.

The table `looks` has a row for each look. It holds numbers and times, and no word of anybody. When
an agent last asked is kept beside the form of the records (`meta`), because a command opens the
records itself and has to say as well that no agent asks.
"""

from __future__ import annotations

import contextlib
import json
import logging
import re
import sqlite3
from dataclasses import dataclass
from typing import Iterable

from jobos import ring
from jobos.server import clock, promises
from jobos.server.refused import Refused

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
    began        REAL,                       -- when its last try began, NULL while it waits
    ended        REAL,
    how          TEXT,                       -- stored, given_up or overtaken, else NULL
    refused      TEXT NOT NULL DEFAULT '',   -- the word of the last refusal of a result
    told_at      REAL,                       -- when its message was given to an agent or the icon
    told         TEXT,                       -- NULL until then, else given, sent, failed, here (by
                                             -- the icon) or bot
    tells        INTEGER NOT NULL DEFAULT 0  -- how often the message was given out
);
CREATE INDEX IF NOT EXISTS looks_by_job ON looks (job, asked_at);
CREATE INDEX IF NOT EXISTS looks_that_go_on ON looks (job) WHERE how IS NULL;
"""

GIVEN_OUT = 3
"""How often a message is given out that nobody could send."""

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
    "nobody": "No agent asks for work{since}. Replies are drafted while they are on and Hermes's "
              "gateway runs.",
    "busy": "It waits for its turn.",
    "due": "It is looked at next.",
}
"""What the person reads of each word of the rule, in the order of its rows. `sentence` fills in
what two of them leave open."""

OVER = "This look is over: something else came of its tasks, or its time was up."
"""What is said to a run that begins too late, or that asks once more at its end."""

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
    """What an agent is to send to the person now, as `telling.due` gives it: `text`, and in `looks`
    the numbers of the looks that it is about, with whatever else whoever sends it has to know. None
    where there is nothing. A text about no look has under `fault` a whole number that stands for
    what it is about. It is kept (`looks_fault:<job>` in `meta`), so that the same thing is not told
    again. This writes nothing."""
    # It reads the chats and the screens. Their modules import the records, which import this one.
    from jobos.server import telling
    return telling.due(store, job, now)


def _place(row) -> tuple[str, str, str]:
    """The conversation of a task or of a look."""
    return row["job"], row["source"], row["conversation"]


def _came(sent: float, filed: float | None) -> float:
    """When a message came: when it was sent by the application's clock, in milliseconds, and at the
    latest when it was filed. The application's clock can be ahead of the server's."""
    return sent / 1000 if filed is None else min(sent / 1000, filed)


def _asked_at(task) -> float:
    """When the message of a task came."""
    return _came(int(task["message"]), task["filed_at"])


class Looks:
    """The looks of one server. `store` is its records, whose connection and lock everything here
    goes over, and `numbers` those of the rule. What takes `db` is a part of the transaction of its
    caller."""

    def __init__(self, store, numbers: Numbers = NUMBERS):
        self._store = store
        self.numbers = numbers
        self._moving = None     # the look that moves its tasks itself, while it does

    # Handing out

    def next(self, job: str, tells: bool | None, now: float) -> dict:
        """What an agent that asks for work is to do now, each None where there is nothing: `look`,
        the number of the look that is handed out to it, and `tell`, what it is to send to the
        person, as `_to_tell` gives it. `tells` says that it has a place to which it can send
        something, and `tell` is None for one that has none: with False the person wants a message
        all the same, and with None they do not, or an older agent does not say (`told_by`).

        The conversations come in the order in which they have waited. A look that is handed out
        now counts as one at work when the message is chosen, because a message waits for those.

        The question itself is noted. The first one of a job says from when on its tasks are looked
        at, so it hands out nothing that was there before.

        While the autopilot of the job is on, `rates` stands beside a look: the agent then also says
        whether another one could do what is asked (`jobos.server.taking`). Without the autopilot
        there is no such key."""
        from jobos.server import once_more, telling_work        # which rest on the records

        with self._store.transaction() as db:
            asked = self._note(db, job, tells, now)
            self._take_back(db, job, now)
            look = self._hand_out(db, job, now, asked)
            tell = _to_tell(self._store, job, now) if tells else None
            if tell and "fault" in tell:
                # There is no look of which it could be noted that this was told.
                db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                           (f"looks_fault:{job}", json.dumps(tell["fault"])))
                tell = {key: value for key, value in tell.items() if key != "fault"}
            if tell and "again" in tell:
                once_more.note(db, job, tell.pop("again"), now)
            if tell:
                tell = telling_work.given(db, job, tell, now)
            for told in tell["looks"] if tell else ():
                db.execute("UPDATE looks SET told = 'given', told_at = ?, tells = tells + 1 "
                           "WHERE job = ? AND id = ?", (now, job, told))
        rates = {"rates": True} if look and self._store.autopilot.is_on(job) else {}
        return {"look": look, "tell": tell, **rates}

    def _note(self, db, job: str, tells: bool | None, now: float) -> dict:
        """Note that an agent asks for work. -> what `_questions` gives, with this question. When
        one asked that can send something is kept by itself, so that another agent beside it which
        cannot does not take its place. Of one that cannot, `_unsent` has what it said."""
        asked = self._questions(job)
        if not _less(asked["at"], now, NOTED_SECONDS) \
                or tells and not _less(asked["tells"], now, NOTED_SECONDS):
            asked["tells"] = now if tells else asked["tells"]
            db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                       (f"looks_asked:{job}", json.dumps({"at": now, "tells": asked["tells"]})))
        if asked["since"] is None:
            db.execute("INSERT INTO meta (key, value) VALUES (?, ?)",
                       (f"looks_since:{job}", json.dumps(now)))
            asked["since"] = now
        unsent, said = self._unsent(job), "here" if tells is None else "bot"
        if not tells and not _less(unsent[said], now, NOTED_SECONDS):
            db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                       (f"looks_unsent:{job}", json.dumps({**unsent, said: now})))
        return {**asked, "at": now}

    def _unsent(self, job: str) -> dict:
        """When an agent of a job last asked for work that has no place to send something to: `bot`,
        where the person wants a message, and `here`, where they do not. To the minute as well."""
        kept = self._store._one("SELECT value FROM meta WHERE key = ?", (f"looks_unsent:{job}",))
        return {"bot": None, "here": None, **(json.loads(kept["value"]) if kept else {})}

    def _questions(self, job: str) -> dict:
        """When agents have asked for work in a job, each None where there was none: `at`, when one
        asked last, `tells`, when one did that can send something to the person, and `since`, when
        one asked for the first time. The first two are to the minute (`NOTED_SECONDS`)."""
        kept = {key.partition(":")[0]: json.loads(value) for key, value in self._store._all(
            "SELECT key, value FROM meta WHERE key IN (?, ?)",
            (f"looks_asked:{job}", f"looks_since:{job}"))}
        return {"at": None, "tells": None, **kept.get("looks_asked", {}),
                "since": kept.get("looks_since")}

    def _hand_out(self, db, job: str, now: float, asked: dict) -> int | None:
        """Hand out the look whose turn it is. -> its number, or None where none is due. `asked` is
        when agents asked for work, with the question that is answered here."""
        looks = self._today(job, now)
        whole = self._job(job, looks, now, asked)
        chats = {}
        for task in self._waiting(job, now, asked):
            chats.setdefault(_place(task), []).append(task)
        waits = self._that_wait(looks)
        by_word = [look for look in waits if look["why"] == "asked"]
        for look in sorted(by_word, key=lambda look: look["asked_at"]):
            if self._stands(_place(look), [], look, looks, whole, now) == "asked":
                return self._begin(db, _place(look), chats.get(_place(look), []), now, look)
        for place, tasks in sorted(chats.items(), key=lambda chat: _asked_at(chat[1][0])):
            again = next((look for look in waits if _place(look) == place), None)
            if self._stands(place, tasks, again, looks, whole, now) == "due":
                return self._begin(db, place, tasks, now, again)
        return None

    @staticmethod
    def _that_wait(looks: list) -> list:
        """Those of these looks that wait for a try."""
        return [look for look in looks if look["how"] is None and look["began"] is None]

    def _stands(self, place: tuple, tasks: list, look, looks: list, whole: dict,
                now: float) -> str:
        """The word of the rule for a conversation in which these `tasks` wait, the oldest first.
        `look` is the one there that waits for a try, or None, `looks` those of the job today and
        `whole` what `_job` says of it. A look that waits was counted when it first began, so it is
        not one more now."""
        others = [other for other in looks if look is None or other["id"] != look["id"]]
        return standing(
            {"asked": look is not None and look["why"] == "asked", "tries": 0,
             "filed": tasks[0]["filed_at"] if tasks else None},
            self._chat(place, tasks, others, now),
            {**whole, "looks": self._counted(others)}, now, self.numbers)

    def _waiting(self, job: str, now: float, asked: dict) -> list[sqlite3.Row]:
        """The tasks of the job that nobody is at and that are looked at by themselves, in the order
        in which their messages were sent. One that is part of another task goes where that one
        goes."""
        return [task for task in self._store._all(
            "SELECT * FROM tasks WHERE job = ? AND state = 'new' AND part_of IS NULL "
            "ORDER BY message, id", (job,))
            if not _old({"filed": task["filed_at"]}, asked, now, self.numbers)]

    def _begin(self, db, place: tuple, tasks: list, now: float, look) -> int:
        """Begin a look at these tasks of a conversation, or the next try of `look`, which waits for
        one, keeps its number and has its own beside them. -> the number."""
        its = self.left(look) if look else []
        number = look["id"] if look else self._made(db, place, "rule", now)
        self._take(db, number, [*its, *(task["id"] for task in tasks)], now)
        db.execute("UPDATE looks SET tries = tries + 1, began = ? WHERE id = ?", (now, number))
        return number

    @staticmethod
    def _made(db, place: tuple, why: str, now: float) -> int:
        """The number of a new look, which has no task yet."""
        return db.execute("INSERT INTO looks (job, source, conversation, tasks, why, asked_at) "
                          "VALUES (?, ?, ?, '[]', ?, ?)", (*place, why, now)).lastrowid

    def _take(self, db, look: int, tasks: Iterable[int], now: float) -> None:
        """Have these tasks, and what is part of them, belong to a look at which somebody is at
        work, beside those that it has."""
        numbers = set(tasks)
        with self.moving(look):
            for task in numbers:
                self._store.tasks.put(db, task, "working", now)
        self._adds(db, look, numbers)

    def _adds(self, db, look: int, numbers: set[int]) -> None:
        """Note these tasks, with what is part of them, as some of a look. A promise that is part of
        one is none of them: nobody looks at it, and the records say by a look's tasks which were
        tried in vain and of which the person was told.

        A look has its own time. What an agent took in a chat is the person's again after a day,
        and what waits for an agent because they asked for it is not (`working_at`)."""
        marks = ", ".join("?" * len(numbers))
        numbers |= {row["id"] for row in db.execute(
            f"SELECT id FROM tasks WHERE part_of IN ({marks}) AND source != ?",
            (*numbers, promises.SOURCE))}
        db.executemany("UPDATE tasks SET working_at = NULL WHERE id = ?",
                       [(number,) for number in numbers])
        numbers |= set(json.loads(self._store._one("SELECT tasks FROM looks WHERE id = ?",
                                                   (look,))["tasks"]))
        db.execute("UPDATE looks SET tasks = ? WHERE id = ?", (json.dumps(sorted(numbers)), look))

    # What the rule is asked with

    def _today(self, job: str, now: float) -> list[sqlite3.Row]:
        """The looks of the job that began today by its clock, and every one that goes on."""
        by = clock.of(self._store, job)
        midnight, _ = by.day(by.date(now))
        # Two questions, each with an index of its own: an agent asks this many times a minute.
        those = "SELECT *, asked_at >= ?2 AS today FROM looks WHERE job = ?1 AND"
        return self._store._all(f"{those} asked_at >= ?2 UNION {those} how IS NULL ORDER BY id",
                                (job, midnight))

    @staticmethod
    def _counted(looks: list) -> int:
        """How many of these count for today. What an agent wrote in a chat with the person does
        not, and neither does a look that nobody was given yet."""
        return sum(look["today"] and look["why"] != "chat" and look["tries"] > 0
                   for look in looks)

    def _at_work(self, look, now: float) -> bool:
        """Whether somebody can be at work on a look: it goes on, and its try is not over."""
        return look["how"] is None and _less(look["began"], now, self.numbers.try_seconds)

    def _job(self, job: str, looks: list, now: float, asked: dict) -> dict:
        """What `standing` asks of a job, but for how many `looks` it has had."""
        return {"there": self._there(job, now), "asked": asked["at"], "since": asked["since"],
                "most": self._store.job_settings.all(job)["looks"],
                "busy": sum(self._at_work(look, now) for look in looks)}

    def _there(self, job: str, now: float) -> float | None:
        """When the last picture of a computer of the job ended, of those that the rule asks for,
        and at the latest when it arrived: the clock of a computer can be ahead."""
        since = int(now) - self.numbers.there - 2 * ring.PERIOD
        return max((min(ring.period_end(row["start"]) if row["ended"] is None else row["ended"],
                        row["received_at"]) for row in self._store._all(
            "SELECT start, ended, received_at FROM segments WHERE job = ? AND track = ? "
            "AND start > ?", (job, ring.VIDEO, since))), default=None)

    def is_there(self, job: str, now: float) -> bool:
        """Whether the person is at a computer of the job, as the rule takes it."""
        return _within(self._there(job, now), now, self.numbers.there)

    def _chat(self, place: tuple, tasks: list, looks: list, now: float) -> dict:
        """What `standing` asks of a conversation in which these `tasks` wait, the oldest first.
        There can be none where the person asked for a look, and then only `busy` counts."""
        theirs, own = (self._store._one(
            "SELECT sent, (SELECT MIN(filed_at) FROM tasks t WHERE t.job = m.job "
            "AND t.source = m.source AND t.conversation = m.conversation AND t.message = m.id) "
            "AS filed FROM messages m WHERE job = ? AND source = ? AND conversation = ? "
            "AND own = ? ORDER BY id DESC LIMIT 1", (*place, whose))
            for whose in (0, 1))
        its = [look for look in looks if _place(look) == place]
        return {"theirs": theirs and _came(theirs["sent"], theirs["filed"]),
                "waits": _asked_at(tasks[0]) if tasks else None,
                "own": own and _came(own["sent"], None),
                "looks": self._counted(its), "busy": any(self._at_work(look, now) for look in its)}

    # What the person is shown

    def today(self, job: str, now: float) -> dict:
        """The looks of a job today: how many are `used` of how many (`most`), those that the person
        asked for among them, `asked_at`, when an agent last asked for work, or None, and `tells`,
        whether one does that can send the person a message. It begins no transaction."""
        asked = self._questions(job)
        return {"used": self._counted(self._today(job, now)),
                "most": self._store.job_settings.all(job)["looks"], "asked_at": asked["at"],
                "tells": self.way(job, now) == "message"}

    def standing(self, job: str, task: int, now: float) -> dict | None:
        """How things stand with a look at one task, as `standings` has it."""
        return self.standings(job, now).get(task)

    def standings(self, job: str, now: float) -> dict[int, dict]:
        """How things stand with a look at the open tasks of a job, by their numbers: the `word` of
        the rule, its `sentence`, and whether the person `asked` for it. That is of the tasks that
        nobody has looked at, of what the person asked for until somebody begins, and as `tried` of
        those for which nothing was stored: the person's own, and those with a reply to which they
        wanted another one. Nothing is said of the others."""
        asked, looks = self._questions(job), self._today(job, now)
        whole, words, chats, wanted = self._job(job, looks, now, asked), {}, {}, set()
        for look in self._store._all("SELECT tasks, asked_at FROM looks WHERE job = ? "
                                     "AND how = 'given_up'", (job,)):
            words |= {task: "tried" for task in json.loads(look["tasks"]) if self._store._one(
                "SELECT 1 FROM tasks t WHERE id = ? AND part_of IS NULL AND (state = 'ready' "
                "OR state = 'yours' AND missing || to_do = '') AND NOT EXISTS (SELECT 1 "
                "FROM drafts WHERE task = t.id AND created_at >= ?)", (task, look["asked_at"]))}
        for task in self._store._all("SELECT * FROM tasks WHERE job = ? AND state = 'new' "
                                     "AND part_of IS NULL ORDER BY message, id", (job,)):
            words[task["id"]] = "old"
            if not _old({"filed": task["filed_at"]}, asked, now, self.numbers):
                chats.setdefault(_place(task), []).append(task)
        waits = self._that_wait(looks)
        for place, tasks in chats.items():
            again = next((look for look in waits if _place(look) == place), None)
            words |= dict.fromkeys([task["id"] for task in tasks],
                                   self._stands(place, tasks, again, looks, whole, now))
        for look in waits:
            if look["why"] == "asked":
                left = self.left(look)
                words |= dict.fromkeys(left, self._stands(
                    _place(look), [], look, looks, whole, now))
                wanted.update(left)
        since = self._written(job, asked["at"], now)
        return {task: {"word": word, "sentence": sentence(word, whole["most"], since),
                       "asked": task in wanted} for task, word in words.items()}

    def _written(self, job: str, at: float | None, now: float) -> str:
        """When something was, as the person reads it by the clock of the job: the time of today,
        and with its day where that is another one."""
        by = clock.of(self._store, job)
        if at is None:
            return ""
        return by.written(at, "%H:%M" if by.date(at) == by.date(now) else "%Y-%m-%d %H:%M")

    def not_sent(self, job: str) -> list[int]:
        """The open tasks of whose reply no message reached the person, although it was given out
        as often as it is."""
        return self._still_open(job, self._store._all(
            "SELECT id, tasks FROM looks WHERE job = ? AND told = 'failed' AND tells >= ? "
            "ORDER BY id", (job, GIVEN_OUT)))

    def told_last(self, job: str) -> list[int]:
        """The open tasks that the last message to the person was about, or the last notice. What
        they answer without a number can be about these. A message of which nobody reported anything
        counts, because it can have arrived."""
        from jobos.server import once_more      # which rests on the records

        last = self._store._one("SELECT MAX(told_at) AS at FROM looks WHERE job = ? "
                                "AND told != 'failed'", (job,))["at"]
        again = once_more.named_since(self._store, job, last or 0.0)
        return again if again is not None else self._still_open(job, self._store._all(
            "SELECT id, tasks FROM looks WHERE job = ? AND told != 'failed' AND told_at = ? "
            "ORDER BY id", (job, last)))

    def last_at(self, job: str, looks: list) -> dict[int, int]:
        """The last look at each task of these looks, which come in the order of their numbers.
        That one tells the person of the task, and no message about another one names it."""
        last: dict[int, int] = {}
        for look in self._store._all("SELECT id, tasks FROM looks WHERE job = ? AND id >= ? "
                                     "ORDER BY id", (job, looks[0]["id"])) if looks else ():
            last |= dict.fromkeys(json.loads(look["tasks"]), look["id"])
        return last

    def _still_open(self, job: str, looks: list) -> list[int]:
        """The tasks of which these looks told the person and that are on the list, each by
        itself."""
        last = self.last_at(job, looks)
        found = {task for look in looks for task in json.loads(look["tasks"])
                 if last[task] == look["id"]}
        return [task for task in sorted(found) if self._store._one(
            "SELECT 1 FROM tasks WHERE id = ? AND part_of IS NULL "
            "AND state NOT IN ('aside', 'closed')", (task,))]

    # What is reported

    def not_made(self, job: str, look: int) -> None:
        """Take back that a look was handed out, because who got it could not begin. That was no
        try, and what it was about waits again. A number that is none of a look of this job at work
        changes nothing: whoever reports it can do nothing about it."""
        with self._store.transaction() as db:
            now, row = self._store.clock(), self._row(job, look)
            if row is None or not self._at_work(row, now):
                return
            self._wait(db, row, now)
            if row["tries"] == 1 and row["why"] == "rule":
                db.execute("DELETE FROM looks WHERE id = ?", (look,))
            else:
                db.execute("UPDATE looks SET tries = tries - 1 WHERE id = ?", (look,))

    def told(self, job: str, looks: list[int], now: float, why: str | None = None,
             turns: Iterable[int] = ()) -> None:
        """Note what became of a message about these looks that was handed out: it was sent, or with
        `why` it was not, which is what the program ended with that was to send it. A look of which
        no message was handed out stays as it is, and one that is reported already. So do `turns` of
        the autopilot, of which the message told as well."""
        from jobos.server import telling_work       # which rests on the records

        with self._store.transaction() as db:
            turns = telling_work.reported(db, job, turns, why is None)
            given = [look for look in looks if self._row(job, look, "told = 'given'")]
            for look in given:
                db.execute("UPDATE looks SET told = ?, told_at = ? WHERE id = ?",
                           ("sent" if why is None else "failed", now, look))
        if (given or turns) and why is not None:
            log.warning("the message about %s of %s was not sent: %s", " and ".join(
                f"{what} {', '.join(map(str, numbers))}"
                for what, numbers in (("looks", given), ("turns", turns)) if numbers), job,
                        why if _WHY.fullmatch(why) else "something else")

    # The life of a look

    def of(self, job: str, look: int) -> sqlite3.Row:
        """The row of a look, or the refusal of a number that is none of this job."""
        row = self._row(job, look)
        if row is None:
            raise Refused(404, "no_look", "This job has no look of that number.")
        return row

    def _row(self, job: str, look: int, where: str = "1") -> sqlite3.Row | None:
        """The look of the job of that number, where `where` is true of it. A number can be one that
        the records could not even ask for."""
        if not 0 < look < 2 ** 62:
            return None
        return self._store._one(f"SELECT * FROM looks WHERE job = ? AND id = ? AND {where}",
                                (job, look))

    def left(self, look) -> list[int]:
        """The tasks that a look still has to settle, by its row, in the order in which their
        messages were sent. One that has ended has none, and one that was handed out to nobody yet
        has all of them. Those that it has settled are in another state, or part of a task that an
        agent has. What anybody else has moved is none of its tasks any more (`moved`)."""
        numbers = json.loads(look["tasks"]) if look["how"] is None else []
        its = f"({', '.join('?' * len(numbers))})"
        return [row["id"] for row in self._store._all(
            f"SELECT id FROM tasks WHERE id IN {its} AND (state IN ('working', 'new') "
            f"AND (part_of IS NULL OR part_of IN {its}) OR ? = 0) ORDER BY message, id",
            [*numbers, *numbers, look["tries"]])]

    def asks(self, job: str, now: float) -> bool:
        """Whether an agent asks for work."""
        return _within(self._questions(job)["at"], now,
                       self.numbers.asked)

    def way(self, job: str, now: float) -> str:
        """How a reply that was written in a chat comes to the person: `message` where an agent asks
        for work that can send one or JobOS's bot tells of it, else `page`."""
        tells = self._questions(job)["tells"]
        return "message" if _within(tells, now, self.numbers.asked) or self.bot_tells(job) \
            else "page"

    def told_by(self, job: str) -> str:
        """Who tells the person that a reply is ready, by the settings of the agent that asked for
        work last: `agent`, which sends it to a place that they have named, `bot`, where they want a
        message and have named no place, and else `here`, the computer that reads the chats, without
        a word of them. That is so by their choice, where an agent of theirs does not say it, and
        where none ever asked.

        It holds while none asks, as over night, so that no message goes to another place because
        an agent was away for a while."""
        asked, unsent = self._questions(job), self._unsent(job)

        def lately(at: float | None) -> bool:
            return None not in (at, asked["at"]) and asked["at"] - at <= self.numbers.asked
        if lately(asked["tells"]):
            return "agent"
        return "bot" if lately(unsent["bot"]) and not lately(unsent["here"]) else "here"

    def bot_tells(self, job: str) -> bool:
        """Whether JobOS's bot in Telegram is where the person is told of a reply."""
        return self.told_by(job) == "bot" and self._store.outbox.reaches(job, "replies", "admin")

    def asked(self, db, task, now: float, anew: bool) -> None:
        """The person wants a look at a task. It comes before what the rule finds, and what is new
        in that conversation goes along. The task is `working` from now on where an agent asks for
        work. Where none does it stays what it is until one takes it.

        One that waits there takes the task as well. One that waits for its next try does so only
        where the task is its own: the others that are left of it are `new` or `working` (`left`),
        and this one can stay what it is. With `anew` it has a look of its own too: the person has
        said something of the last reply, and a look is given one such word."""
        waits = None if anew else self._store._one(
            "SELECT * FROM looks WHERE job = ? AND source = ? AND conversation = ? "
            "AND how IS NULL AND began IS NULL", _place(task))
        if waits and waits["tries"] and task["id"] not in self.left(waits):
            waits = None
        look = waits["id"] if waits else self._made(db, _place(task), "asked", now)
        # A reply that awaited them when they asked first awaits them again after the last try.
        db.execute("UPDATE looks SET why = 'asked', asked_at = ? WHERE id = ? AND why != 'asked'",
                   (now, look))
        with self.moving(look):
            self.moved(db, task["id"], now)
            if self.asks(task["job"], now):
                self._store.tasks.put(db, task["id"], "working", now)
        self._adds(db, look, {task["id"]})

    def has(self, task: int) -> bool:
        """Whether somebody is at work on a look that still has to settle a task."""
        return any(task in self.left(look) for look in self._store._all(
            "SELECT * FROM looks WHERE how IS NULL AND began IS NOT NULL"))

    def in_a_chat(self, db, first, tasks: list[int], at: float) -> None:
        """An agent wrote a reply to these tasks in a chat with the person, which is ready with the
        `first` one. It has the row of a look that ended as it began, so that the person is told of
        it in the way in which they are told of every other one."""
        look = self._over(db, first, tasks, at, "stored")
        db.execute("UPDATE drafts SET look = ? WHERE task = ? AND state = 'ready'",
                   (look, first["id"]))

    def given(self, db, task, at: float) -> None:
        """An agent has given the person the reply that is ready for this task, in the chat in which
        they began the work on it. No message brings them the same one: only the last look at a task
        is told of, which this is, and none that was overtaken. A look that they had asked for and
        that nobody has begun is taken back, as by everything else that they do with a task."""
        self.moved(db, task["id"], at)
        self._over(db, task, [task["id"]], at, "overtaken")

    def ahead(self, db, look: int, first, tasks: list[int], at: float) -> None:
        """A look that goes on has stored a reply to these tasks, which is ready with the `first`
        one. It has a row of its own, as a reply from a chat has, so that a message goes now, comes
        again where it could not be sent, and leaves the rest to the message of the look. Nobody was
        given that row, so it is no look of the day. The reply itself still names the look that
        wrote it."""
        self._over(db, first, tasks, at, "stored", self.of(first["job"], look)["why"])

    def _over(self, db, first, tasks: list[int], at: float, how: str, why: str = "chat") -> int:
        """Write the row of something that ended as it began. -> its number."""
        look = self._made(db, _place(first), why, at)
        db.execute("UPDATE looks SET tasks = ?1, began = ?2, ended = ?2, how = ?3 WHERE id = ?4",
                   (json.dumps(tasks), at, how, look))
        return look

    def goes_on(self, db, job: str, look: int, seen: str) -> list[int]:
        """Whoever is at work on a look is given its conversation as it is now, for which `seen`
        stands. What was asked there since the look was handed out belongs to it from then on. ->
        the tasks that it has to settle. Refused is a look at which nobody can be at work: one that
        has ended, or whose try is over."""
        row, now = self.of(job, look), self._store.clock()
        if not self._at_work(row, now):
            raise Refused(409, "closed", OVER)
        self._take(db, look, [
            task["id"] for task in self._waiting(job, now, self._questions(job))
            if _place(task) == _place(row)], now)
        db.execute("UPDATE looks SET seen = ? WHERE id = ?", (seen, look))
        return self.left(self.of(job, look))

    @contextlib.contextmanager
    def storing(self, db, job: str, look: int | None, at: float):
        """While something is stored for tasks of a look, or by somebody else, for whom `look` is
        None. The list that it gives has afterward what the look has still to settle. The look ends
        where that is nothing."""
        left = []
        with self.moving(look):
            yield left
        if look is not None:
            left += self.left(self.of(job, look))
            if not left:
                self._end(db, look, "stored", at)

    def refused(self, job: str, look: int | None, code: str) -> None:
        """Keep the word with which a result of a look was refused, and how often that was because
        the conversation went on. Nothing changes of a look that has ended."""
        if look is not None and self._row(job, look, "how IS NULL"):
            with self._store.transaction() as db:
                db.execute("UPDATE looks SET refused = ?1, went_on = went_on + (?1 = 'went_on') "
                           "WHERE id = ?2", (code, look))

    @contextlib.contextmanager
    def moving(self, look: int | None):
        """While a look moves its tasks itself, within one transaction. They stay its own."""
        self._moving = look
        try:
            yield
        finally:
            self._moving = None

    def moved(self, db, task: int, at: float) -> bool:
        """A task is brought into a state, with what is part of it. It leaves the look that has it,
        unless it is that look which moves it, and a look that has nothing left to settle ends with
        that. -> whether it left one."""
        looks = [look for look in db.execute("SELECT * FROM looks WHERE how IS NULL").fetchall()
                 if look["id"] != self._moving]
        gone = {row["id"] for row in db.execute(
            "SELECT id FROM tasks WHERE id = ?1 OR part_of = ?1", (task,))} if looks else set()
        had = [look for look in looks if gone & set(json.loads(look["tasks"]))]
        for look in had:
            rest = [number for number in json.loads(look["tasks"]) if number not in gone]
            db.execute("UPDATE looks SET tasks = ? WHERE id = ?", (json.dumps(rest), look["id"]))
            if not self.left(self.of(look["job"], look["id"])):
                self._end(db, look["id"], "stored" if rest else "overtaken", at)
        return bool(had)

    def over(self, job: str) -> None:
        """Take back the looks of a job whose try is over (`_take_back`). An agent that asks for
        work has this done as well. Where none asks any more, a delivery of a reader has it done,
        and the person who asks for a reply or looks at the tasks: with an agent and a reader that
        have stopped, a task would be said to be with the agent for good. It begins no transaction
        where there is nothing to take back. The promises that an agent took in a chat go back with
        them (`Tasks.over`)."""
        self._store.tasks.over(job)
        now = self._store.clock()
        if any(look["began"] is not None and not self._at_work(look, now) for look in
               self._store._all("SELECT * FROM looks WHERE job = ? AND how IS NULL", (job,))):
            with self._store.transaction() as db:
                self._take_back(db, job, now)

    def _take_back(self, db, job: str, now: float) -> None:
        """Take back each look whose try is over before something was stored for every task. What is
        left of it waits for the next try, by the rule like everything that waits. After the last
        one the look is given up, and what is left is the person's."""
        for look in db.execute("SELECT * FROM looks WHERE job = ? AND how IS NULL "
                               "AND began IS NOT NULL", (job,)).fetchall():
            if self._at_work(look, now):
                continue
            if look["tries"] < self.numbers.tries:
                self._wait(db, look, now)
            else:
                self._give_up(db, look, now)

    def _wait(self, db, look, now: float) -> None:
        """Nobody is at work on a look any more, and what is left of it waits again. What the person
        asked for stays with their agent."""
        if look["why"] == "rule":
            with self.moving(look["id"]):
                for task in self.left(look):
                    self._store.tasks.put(db, task, "new", now)
        db.execute("UPDATE looks SET began = NULL WHERE id = ?", (look["id"],))

    def _give_up(self, db, look, now: float) -> None:
        """What is left of a look is the person's. A reply that awaited them when they asked for
        another one awaits them again as it was. A part goes with the task that leads it."""
        with self.moving(look["id"]):
            for task in self.left(look):
                if self._store._one("SELECT part_of FROM tasks WHERE id = ?", (task,))["part_of"]:
                    continue
                back = db.execute(
                    "UPDATE drafts SET state = 'ready', replaced_at = NULL WHERE task = ?1 "
                    "AND state = 'superseded' AND replaced_at >= ?2 AND gone_at IS NULL AND round "
                    "= (SELECT MAX(round) FROM drafts WHERE task = ?1)", (task, look["asked_at"]))
                self._store.tasks.put(db, task, "ready" if back.rowcount else "yours", now)
        self._end(db, look["id"], "given_up", now)

    @staticmethod
    def _end(db, look: int, how: str, at: float) -> None:
        db.execute("UPDATE looks SET how = ?, ended = ? WHERE id = ?", (how, at, look))
