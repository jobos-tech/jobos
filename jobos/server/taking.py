"""Which tasks the autopilot takes by itself, and in which order the turns of a job run.

At first the agent works what the person hands to it (`jobos.server.autopilot`). With the way
`by-itself`, which a command alone sets, it also takes tasks that nobody has handed to it. The rule
for that stands in one function (`standing`). It answers with a word, and each word has its reason
in the log.

A look comes first, as at every question in a chat (`jobos.server.looks`). It costs little and
changes nothing, and what it stores says whether there is work: something is left to do, also beside
a reply, or something is missing for one, which an agent with a browser and the files of the job may
find out. A reply that is ready and a message that needs none are no work. While the autopilot is
on, the look also says whether an agent could do it without the person, and why (`SAID`). Without
that word nothing is taken.

What is taken is worked with nobody watching, so the rule leaves with the person what is in doubt:

- what was there before the moment since which the autopilot takes tasks by itself, so that a list
  of weeks is not worked on the day on which it is switched on;
- what anybody but a look has done something with since (`Taking.moved`). The person took it,
  answered it, waits for somebody, or is at it with an agent in a chat;
- what they said is not for their agent (`Taking.keep`), until they hand it over, and with it what
  asks for the same or adds to it (`jobos.server.additions`);
- a message of which nothing tells that it is for the person (`addressing.certain`), and what
  stands in a chat of which they want nothing;
- what an agent has made, and what an agent was at already.

What was handed over and waits, and what is due, stand in one line (`Taking.line`). The more urgent
goes first, then what is due by a nearer day, what has waited longer, and what is smaller. A look
says how urgent and how large a task is, as far as it can tell. What waits for an hour although it
could have been given out rises a step, so that nothing is passed over for good, and never to
`urgent`. What the person sets goes before all of that. Nothing that runs is stopped for another
task.

A task that is due is handed over as the person does it, with `program` as its way, at the moment at
which it is its turn and there is a place for it (`Taking.take`). Until then it is the person's, and
whatever they do with it goes first.

The table has a row for each task that was filed or looked at while this mattered. A job without the
autopilot has none.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Callable, NamedTuple

from jobos.server import autopilot, changes, clock, promises, tasks
from jobos.server.refused import Refused

HANDED_OVER, BY_ITSELF = "handed-over", "by-itself"
WAYS = {HANDED_OVER: "only what you hand to it",
        BY_ITSELF: "by itself what is work for your agent, from now on"}
"""What the autopilot of a job takes, each way with the words of the log."""

SAID = ("agent", "agent_why", "urgency", "size")
"""What a look says of a task beside its result, by the keys with which it is stored: whether an
agent could do it without the person, `yes` or `no`, and why, in a sentence; how urgent it is, and
how large."""

WHY = 200
"""How many characters of that sentence are kept."""

URGENCIES = ("urgent", "high", "normal", "low")
"""How urgent a task is, in the order in which they go: something is down or somebody cannot work;
somebody is held up, or it is due today; what is neither; and what nobody waits for."""

SIZES = ("small", "medium", "large")
"""How large a task is for an agent: some minutes of work, what is between, and hours."""

NORMAL, MEDIUM = "normal", "medium"
"""What a task is of which nobody has said it."""

DUE = "It waits since {at}, and your agent takes it by itself."
"""What is said of a task that is taken as soon as it is its turn and there is a place for it."""

A_DAY, MOST = 10, 50
"""How many tasks a job's autopilot takes by itself in a day where the person has set no other
number, and how many they may set."""

HOUR = 3600.0
"""After how many seconds a task rises a step that could have been given out. Waits that began
within the same hour count as equally long, or the size of a task would never count."""

LOOKED = "an agent can"
"""With what each reason in the log begins that rests on what a look, or the daily pass, says of a
task: whether an agent can do it. Why they said so is shown beside such a line."""

REASONS = {
    "old": "it is from before the autopilot took tasks by itself",
    "made": "an agent has made it",
    "kept": "you said that it is not for your agent",
    "worked": "your agent was at it already",
    "yours": "you have done something with it yourself",
    "no_chat": "you want nothing of its chat",
    "unsure": "nothing tells that its message is for you",
    "unsaid": "nobody has said whether an agent can do it",
    "person": f"{LOOKED}not do it without you",
}
"""Why a task with something to do is left to the person, by the words of the rule and in their
order."""

TABLES = """
CREATE TABLE IF NOT EXISTS autopilot_tasks (
    task    INTEGER PRIMARY KEY REFERENCES tasks(id),
    job     TEXT NOT NULL REFERENCES jobs(slug),
    certain INTEGER,                    -- whether something tells that it is for the person
    said_at REAL,                       -- when a look stored something of it, NULL where none did
    agent   INTEGER,                    -- whether an agent could do it alone, NULL where unsaid
    reason  TEXT NOT NULL DEFAULT '',   -- why, in the words of the look
    urgency TEXT,                       -- a word of `URGENCIES`, NULL where the look said none
    size    TEXT,                       -- a word of `SIZES`, NULL where the look said none
    own_urgency TEXT,                   -- the same as the person has set it, NULL where unset
    own_size TEXT,
    first_at REAL,                      -- when the person put the turn that waited then first
    left_at REAL,                       -- when somebody else than a look did something with it
    kept_at REAL                        -- when the person said that it is not for their agent
);
CREATE INDEX IF NOT EXISTS autopilot_tasks_by_job ON autopilot_tasks (job);
"""

HELD = "EXISTS (SELECT 1 FROM autopilot_tasks a WHERE a.task = t.id AND a.reason != '')"
"""Whether there are words of a look here about the task `t` (`jobos.server.forgetting`)."""

KEPT = ("EXISTS (SELECT 1 FROM tasks x JOIN autopilot_tasks k ON k.task = x.id "
        "WHERE (x.id = t.id OR x.part_of = t.id) AND k.kept_at IS NOT NULL)")
"""Whether the person said of the task `t`, or of a part of it, that it is not for their agent."""

_THEIRS = ("yours", "waiting", "working", "ready")
"""The states into which somebody brings a task by doing something with it. What is set aside or
closed comes back by one of these."""

_WORK = (f"t.state IN ('yours', 'ready') AND t.part_of IS NULL AND (t.source = '{promises.SOURCE}' "
         "OR t.to_do || t.missing != '')")
"""Whether a task `t` is the person's and has something to do. A promise is that by itself."""

_CAME = (f"CASE t.source WHEN '{promises.SOURCE}' THEN COALESCE((SELECT s.at FROM statements s "
         "WHERE s.job = t.job AND s.id = t.message), t.filed_at) ELSE t.filed_at END")
"""When a task `t` came: when its message was filed, and a promise when it was said. The daily pass
can find that weeks later."""


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


class Waits(NamedTuple):
    """What waits for the agent: a `task` as `Taking.of` gives it, the `turn` at it that waits, or
    None where it is taken by itself, and `since` when it was handed over or can be taken. An answer
    of the person makes a new turn, and the task has waited since before it. `full` is None, or why
    nothing more is taken today, and until when."""

    task: sqlite3.Row
    turn: sqlite3.Row | None
    since: float
    full: autopilot.NotYet | None = None

    def _until(self) -> float:
        """Until when it was held back, or 0 where nobody named a time."""
        until = self.turn["held_until"] if self.turn else self.full and self.full.until
        return until or 0.0

    def held(self, now: float) -> str:
        """Why it cannot be given out now, or nothing."""
        why = self.turn["held"] if self.turn else self.full.why if self.full else ""
        return "" if 0 < self._until() <= now else why

    def first(self) -> bool:
        """Whether the person has put it first since it was handed over."""
        return (self.task["first_at"] or 0) >= self.since

    def urgency(self, now: float) -> str:
        """How urgent it is: as the person set it, else as it was said, and a step more once it
        could have been given out for an `HOUR` and was not. That makes nothing `urgent`."""
        word = _urgency(self.task)
        could = max(self.turn["asked_at"] if self.turn else self.since, self._until())
        if self.task["own_urgency"] or self.held(now) or now - could < HOUR:
            return word
        return {"low": NORMAL, NORMAL: "high"}.get(word, word)

    def place(self, now: float) -> tuple:
        """By which it stands among the others. Of those that the person has put first the last one
        goes first. What is wanted for a later time has waited since then, and what Hermes refused
        for a while (`not_before`) since it was handed over."""
        task, refused = self.task, self.turn is not None and self.turn["not_before"] is not None
        since = self.since if refused else max(self.since, self._until())
        return (-task["first_at"] if self.first() else 0, URGENCIES.index(self.urgency(now)),
                task["deadline"] or "9", since // HOUR, SIZES.index(_size(task)), since,
                task["id"])


def standing(task: Any, since: float) -> str:
    """Whether a task that is the person's and has something to do (`_WORK`) is taken by itself:
    `due`, or the first of `REASONS` that fits.

    `task` has the columns of the task and those of its row here, when it `came`, the `follow` of
    its conversation, in `turns` how many turns there were at it, and whether it is `theirs`
    (`KEPT`). `since` is from when on tasks are taken."""
    promised = promises.is_one(task)
    if task["came"] <= since:
        return "old"
    if not promised and task["source"] not in tasks.SOURCES:
        return "made"
    if task["theirs"]:
        return "kept"
    if task["turns"]:
        return "worked"
    if task["left_at"] is not None:
        return "yours"
    if task["follow"] == "none":
        return "no_chat"
    if not promised and not task["certain"]:
        return "unsure"
    if task["agent"] is None:
        return "unsaid"
    return "due" if task["agent"] else "person"


def ready(pilot: autopilot.Autopilot, job: str) -> list[sqlite3.Row]:
    """The turns of a job that wait, in the order in which they may run (`Autopilot.ready`)."""
    store = pilot.store
    return [one.turn for one in store.taking.line(job, store.clock()) if one.turn is not None]


def _urgency(task: Any) -> str:
    return task["own_urgency"] or task["urgency"] or NORMAL


def _size(task: Any) -> str:
    return task["own_size"] or task["size"] or MEDIUM


def _said(given: dict) -> dict:
    """What is said of a task by the keys of `SAID`, as the columns that have it. A word that is
    none of them counts as not said, and the reason is cut: nobody loses a result for it."""
    from jobos.server import telling      # which rests on the records

    agent, why = given.get("agent"), given.get("agent_why")
    if isinstance(agent, str):
        agent = True if autopilot._is_yes(agent) else False if autopilot._is_no(agent) else None
    return {"agent": agent if isinstance(agent, bool) else None,
            "reason": telling._line(tasks.storable(why), WHY) if isinstance(why, str) else "",
            "urgency": _word(given.get("urgency"), URGENCIES),
            "size": _word(given.get("size"), SIZES)}


def _word(given: Any, words: tuple[str, ...]) -> str | None:
    word = given.strip().lower() if isinstance(given, str) else None
    return word if word in words else None


class Taking:
    """What the autopilot takes by itself on one server. `store` is its records. What takes `db` is
    a part of the transaction of its caller."""

    def __init__(self, store):
        self.store = store

    # The way

    def settings(self, job: str) -> dict:
        """What the autopilot of a job `takes`, one of `WAYS`; `since` when it takes that, or None
        where it was never on; and how many it takes `a_day`."""
        return {"takes": HANDED_OVER, "since": None, "a_day": A_DAY,
                **(self._kept(_key(job)) or {})}

    def by_itself(self, job: str) -> bool:
        """Whether the autopilot of a job is on and takes tasks by itself."""
        return self.settings(job)["takes"] == BY_ITSELF and self.store.autopilot.is_on(job)

    def set(self, job: str, takes: str | None = None, a_day: int | None = None) -> dict:
        """Set what the autopilot of a job takes or how many it takes by itself in a day, or both,
        and return what `settings` gives then. By itself it takes what is filed from the moment on
        in which that is set. Only the command of the terminal calls this. Raises `Refused` for what
        is no way, and for a number that is not from 1 to `MOST`."""
        if takes is not None and (not isinstance(takes, str) or takes not in WAYS):
            raise Refused(400, "bad_request", f"The autopilot takes {' or '.join(WAYS)}.")
        if a_day is not None and (type(a_day) is not int or not 1 <= a_day <= MOST):
            raise Refused(400, "bad_request", f"The autopilot takes 1 to {MOST} tasks a day by "
                                              "itself.")
        with self.store.transaction() as db:
            kept, now = self.settings(job), self.store.clock()
            if takes not in (None, kept["takes"]):
                self._keep(db, job, takes=takes, since=now)
                changes.made(db, now, "command", "setting_set", job,
                             f"the way of the autopilot to {takes}")
                self.store.autopilot.say(job, now, "takes", None, f"{WAYS[takes]}, as you set it "
                                         "with a command", db=db)
            if a_day not in (None, kept["a_day"]):
                self._keep(db, job, a_day=a_day)
                changes.made(db, now, "command", "setting_set", job,
                             f"how many tasks the autopilot takes in a day to {a_day}")
        return self.settings(job)

    def switched(self, db, job: str, now: float) -> None:
        """The autopilot of a job was switched on or off. What was filed until now is left to the
        person."""
        self._keep(db, job, since=now)

    def _keep(self, db, job: str, **sets) -> None:
        self._put(db, _key(job), {**self.settings(job), **sets})

    def _kept(self, key: str) -> Any:
        """What stands under a key of the records, or None."""
        row = self.store._one("SELECT value FROM meta WHERE key = ?", (key,))
        return json.loads(row[0]) if row else None

    @staticmethod
    def _put(db, key: str, value: Any) -> None:
        db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                   (key, json.dumps(value)))

    def told(self, job: str) -> dict:
        """What the person sees of a job: what `Autopilot.told` gives; what it `takes`; whether an
        agent `looks` at what colleagues ask, without which nothing is taken; how many it has
        `taken` by itself in this `day`, and `of` how many; and in `waits` what waits for the agent,
        in the order in which it is given out.

        Each of these has the number of the `task` and of the `turn` that was handed over for it, or
        None where it is taken by itself; who asked what and where; what it `says` of itself with a
        time `at`, as a turn does; how urgent and how large it is, whether that is the person's
        `own` word, and whether they put it `first`; the day `by` which it is to be done; and why it
        was `held` back and `until` when, as the turn has it."""
        now, kept, looks = self.store.clock(), self.settings(job), self.store.looks
        today = looks.today(job, now)
        asked = today["asked_at"]
        return {**self.store.autopilot.told(job), "takes": kept["takes"],
                "looks": bool(today["most"] and asked and now - asked <= looks.numbers.asked),
                "day": {"taken": self._taken(job, now), "of": kept["a_day"]},
                "waits": [self._shown(job, one, now) for one in self.line(job, now)]}

    def _shown(self, job: str, one: Waits, now: float) -> dict:
        task = tasks._task(self.store.tasks._found(job, one.task["id"]))
        says, at = autopilot._stands(one.turn) if one.turn else (
            f"It waits since {{at}}: {one.full.why}." if one.full else DUE, one.since)
        return {"task": task["id"], "turn": one.turn["id"] if one.turn else None,
                "from": task["author"], "where": task["title"], "asks": task["text"],
                "says": says, "at": at, "urgency": one.urgency(now), "size": _size(one.task),
                "by": one.task["deadline"], "first": one.first(), "held": one.held(now),
                "own": bool(one.task["own_urgency"] or one.task["own_size"]),
                "until": one._until() or None}

    # What is known of a task

    def filed(self, db, job: str, task: int, certain: Callable[[], bool]) -> None:
        """The message of a task was filed or edited. `certain` says whether something tells that
        it is for the person. What they have set of the task, and that they have it, holds for its
        new words as well: an edit makes a new task of them."""
        if self.by_itself(job):
            self._note(db, job, task, certain=certain())
        before = db.execute(
            "SELECT a.own_urgency, a.own_size, a.left_at, a.kept_at FROM tasks n JOIN tasks o "
            "ON o.job = n.job AND o.source = n.source AND o.conversation = n.conversation "
            "AND o.message = n.message AND o.version < n.version "
            "JOIN autopilot_tasks a ON a.task = o.id WHERE n.id = ? "
            "ORDER BY o.version DESC LIMIT 1", (task,)).fetchone()
        if before and any(before):
            self._note(db, job, task, **dict(before))

    def judged(self, db, job: str, task: int, given: dict, now: float) -> None:
        """A look has stored something of a task, or the daily pass has written down a promise.
        `given` has what they say of it by the keys of `SAID`. A reason that holds what looks like a
        password is left out. What is left to the person leaves a line in the log."""
        from jobos.server import rests      # which rests on the records

        if not self.store.autopilot.is_on(job):
            return
        said = _said(given)
        if rests.holds_a_secret(said["reason"], rests.secrets(self.store, job)):
            said["reason"] = ""
        self._note(db, job, task, **said, said_at=now)
        if self.by_itself(job):
            for row in self._rows(f"t.id = ? AND {_WORK}", task):
                word = standing(row, self.settings(job)["since"])
                if word != "due":
                    self.store.autopilot.say(job, now, "left", task, REASONS[word], db=db)

    def moved(self, db, task: int, at: float, state: str | None) -> bool:
        """A task is brought into a `state`. Where neither a look nor a turn does that, the task is
        the person's from now on. -> whether an agent could have had it until then."""
        if state not in _THEIRS or self.store.looks._moving is not None \
                or self.store.autopilot._moving:
            return False
        [job] = db.execute("SELECT job FROM tasks WHERE id = ?", (task,)).fetchone()
        if not self.by_itself(job):
            return False
        return self.leave(db, job, task, at)

    def leave(self, db, job: str, task: int, at: float) -> bool:
        """Leave a task to the person for good: it is worked only where they hand it over. ->
        whether an agent could have had it until then."""
        before = db.execute("SELECT agent, left_at FROM autopilot_tasks WHERE task = ?",
                            (task,)).fetchone()
        if before and before["left_at"] is not None:
            return False
        self._note(db, job, task, left_at=at)
        return bool(before and before["agent"])

    def of(self, task: int) -> sqlite3.Row:
        """A task with its row here, as `standing` and `Waits` take it. Where it has none, the
        columns of that are empty."""
        [found] = self._rows("t.id = ?", task)
        return found

    def _rows(self, which: str, value: Any) -> list[sqlite3.Row]:
        return self.store._all(
            "SELECT t.*, a.certain, a.said_at, a.agent, a.reason, a.urgency, a.size, "
            f"a.own_urgency, a.own_size, a.first_at, a.left_at, {KEPT} AS theirs, c.follow, "
            f"{_CAME} AS came, "
            "(SELECT COUNT(*) FROM autopilot_turns u WHERE u.task = t.id) AS turns "
            "FROM tasks t LEFT JOIN autopilot_tasks a ON a.task = t.id LEFT JOIN conversations c "
            "ON c.job = t.job AND c.source = t.source AND c.id = t.conversation "
            f"WHERE {which}", (value,))

    @staticmethod
    def _note(db, job: str, task: int, **columns) -> None:
        """Write these columns of the row of a task, which is made where there is none."""
        sets = ", ".join(f"{name} = excluded.{name}" for name in columns)
        db.execute(f"INSERT INTO autopilot_tasks (task, job, {', '.join(columns)}) "
                   f"VALUES (?, ?{', ?' * len(columns)}) ON CONFLICT (task) DO UPDATE SET {sets}",
                   (task, job, *columns.values()))

    def forget(self, db, task: int) -> None:
        """Take out what a look said of a task, and of what is part of it, in words."""
        db.execute("UPDATE autopilot_tasks SET reason = '' WHERE task IN "
                   "(SELECT id FROM tasks WHERE id = ?1 OR part_of = ?1)", (task,))

    # What the person sets

    def rank(self, job: str, task: int | str, way: str, urgency: str | None = None,
             size: str | None = None) -> dict:
        """Set how urgent a task is, one of `URGENCIES`, how large, one of `SIZES`, or both. `way`
        is the way by which that came, as the record of changes names it. -> both as they are now.
        What a look says, how long the task waits and an edit of its message change nothing of it.

        A task that is part of another one is set as that one. Refused are 400 `bad_request`, for
        what is no such word and where neither is given, and what `_open` refuses."""
        given = [(word, words) for word, words in ((urgency, URGENCIES), (size, SIZES))
                 if word is not None]
        if not given or any(_word(word, words) != word for word, words in given):
            raise Refused(400, "bad_request", "A task is urgent, high, normal or low, and small, "
                                              "medium or large. Say one of these or both.")
        with self.store.transaction() as db:
            before = self._open(job, task)
            number, now = before["id"], self.store.clock()
            sets = {name: word for name, word in (("own_urgency", urgency), ("own_size", size))
                    if word is not None and word != before[name]}
            if sets:
                self._note(db, job, number, **sets)
                self.store.autopilot.say(job, now, "set", number, _ranked(
                    urgency or _urgency(before), size or _size(before)), db=db)
                changes.made(db, now, way, "task_ranked", job, str(number))
            after = self.of(number)
        return {"urgency": _urgency(after), "size": _size(after)}

    def first(self, job: str, task: int | str, way: str) -> int:
        """Have a task given to the agent before all others that wait. One that is not with it is
        handed over with that, and a job that rests goes on, as with every hand-over of the person.
        -> the number of the turn. Refused are what `_open` and `Autopilot.hand_over` refuse."""
        pilot = self.store.autopilot
        with self.store.transaction() as db:
            number = self._open(job, task)["id"]
            turn = next((turn["id"] for turn in pilot.waiting(job) if turn["task"] == number), None)
            if turn is None:
                turn = pilot.hand_over(job, number, None, way, db=db)
            pilot._rest(db, job, None)
            now = self.store.clock()
            self._note(db, job, number, first_at=now)
            pilot.say(job, now, "first", number, "you want it before the others", turn=turn, db=db)
            changes.made(db, now, way, "task_first", job, str(number))
        return turn

    def keep(self, job: str, task: int | str, way: str) -> None:
        """The person says that a task is not for the agent, and so it is theirs until they hand it
        over. A turn that is not over is stopped, and what the agent asked or left undone there
        needs them no more. A reply that is ready stays. `way` is as in `first`. Refused are 404
        `no_task` and 409 `closed`."""
        pilot = self.store.autopilot
        with self.store.transaction() as db:
            before, now, stopped = self._open(job, task, on=False), self.store.clock(), False
            number = before["id"]
            turns = pilot._open_turns(db, number)
            for turn in turns:
                if turn["state"] != "over":
                    pilot.stop(job, turn["id"], way, db=db)
                    stopped = True
                else:
                    pilot._settle(db, turn, now)
            self.keeps(db, job, number, now)
            if not stopped and (turns or not before["theirs"]):
                pilot.say(job, now, "left", number, REASONS["kept"], db=db)
                changes.made(db, now, way, "turn_stopped", job, str(number))

    def keeps(self, db, job: str, task: int, at: float) -> None:
        """Mark a task as one that is not for the agent."""
        self.leave(db, job, task, at)
        self._note(db, job, task, kept_at=at)

    def is_kept(self, task: int) -> bool:
        """Whether the person said of a task, or of a part of it, that it is not for the agent."""
        return bool(self.store._one(f"SELECT {KEPT} FROM tasks t WHERE id = ?", (task,))[0])

    @staticmethod
    def gives(db, task: int) -> None:
        """The person hands a task over, with all that is part of it: it is for the agent now."""
        db.execute(f"UPDATE autopilot_tasks SET kept_at = NULL WHERE task IN {autopilot.ITS}",
                   (task,))

    def _open(self, job: str, task: int | str, on: bool = True) -> sqlite3.Row:
        """A task that can have a place in the line, as `of` gives it, and where it is part of
        another one that one. Refused are 409 `off`, where it has to be `on`, 404 `no_task` and 409
        `closed`."""
        pilot = self.store.autopilot
        if on:
            pilot._held_on(job)
        found = pilot._task(job, task)
        if found["state"] == "closed":
            raise Refused(409, "closed", f"Task {found['id']} is closed. Open it again first.")
        return self.of(found["id"])

    # Taking

    def line(self, job: str, now: float) -> list[Waits]:
        """What waits for the agent in a job, in the order in which it is given out: the turns that
        were handed over, and the tasks that are taken by themselves."""
        waits = [Waits(self.of(turn["task"]), turn, self._handed(turn))
                 for turn in self.store.autopilot.waiting(job)]
        full = self._full(job, now)
        waits += [Waits(task, None, task["said_at"], full) for task in self._due(job)]
        return sorted(waits, key=lambda one: one.place(now))

    def _taken(self, job: str, now: float) -> int:
        """How many turns the autopilot of a job has begun by itself in the day of this moment, by
        the clock of the job, and how many are to begin still. What came of them changes nothing of
        that, and one that was cut off counts for the day of its first go. A turn that is over and
        never began counts for none: the person has taken its task back, or its message goes on in a
        turn of another task."""
        by = clock.of(self.store, job)
        return self.store._one(
            "SELECT COUNT(*) FROM autopilot_turns WHERE job = ?1 AND way = 'program' AND "
            "COALESCE(first_began, began, CASE state WHEN 'waits' THEN ?2 END) >= ?2",
            (job, by.day(by.date(now))[0]))[0]

    def _full(self, job: str, now: float) -> autopilot.NotYet | None:
        """Why nothing more is taken by itself in this day, and until when, or None."""
        a_day, by = self.settings(job)["a_day"], clock.of(self.store, job)
        if self._taken(job, now) < a_day:
            return None
        what = f"the {a_day} tasks" if a_day > 1 else "the one task"
        return autopilot.NotYet(f"it has taken {what} of today by itself",
                                by.day(by.date(now))[1])

    def _handed(self, turn: sqlite3.Row) -> float:
        """When the task of a turn was handed over last, which an answer is not."""
        return self.store._one("SELECT MAX(asked_at) FROM autopilot_turns WHERE task = ? "
                               "AND answers IS NULL AND id <= ?", (turn["task"], turn["id"]))[0]

    def order(self) -> list[str]:
        """The jobs of which a turn waits, the one first whose turn is next of all: an urgent task
        takes the next free place, whatever job it is of. What is held back counts for nothing."""
        now = self.store.clock()
        return sorted(self.store.autopilot.jobs(), key=lambda job: min(
            ((bool(one.held(now)), one.place(now)) for one in self.line(job, now) if one.turn)))

    def _due(self, job: str) -> list[sqlite3.Row]:
        """The tasks of a job that are taken by themselves as soon as it is their turn."""
        since = self.settings(job)["since"]
        return [task for task in self._rows(f"a.job = ? AND {_WORK}", job)
                if standing(task, since) == "due"] if self.by_itself(job) else []

    def jobs(self) -> list[str]:
        """The jobs of which a task is due."""
        return [row["slug"] for row in self.store._all("SELECT slug FROM jobs ORDER BY slug")
                if self._due(row["slug"])]

    def take(self, now: float | None = None) -> list[int]:
        """Hand over the tasks that are due, whose turn it is and for which there is a place now. ->
        the numbers of their turns. The line is that of all jobs in which something can begin. What
        is held back has no place in it, and neither has what is more than a job takes in a day.
        Where nothing is to be taken, this writes nothing."""
        now = self.store.clock() if now is None else now
        pilot, turns = self.store.autopilot, []
        due = [job for job in self.jobs() if not pilot.resting(job, now) and (
            (full := self._full(job, now)) is None or full != self._said_full(job))]
        if not due or pilot.free(now) <= 0:
            return []
        with self.store.transaction() as db:        # what anybody did meanwhile holds
            line = [(one.place(now), job, one) for job in {*due, *pilot.jobs()}
                    if pilot.is_on(job) and not pilot.resting(job, now)
                    for one in self.line(job, now) if not one.held(now)]
            left = {job: self.settings(job)["a_day"] - self._taken(job, now) for job in due}
            places = pilot.free(now)
            for _, job, one in sorted(line):
                if places <= 0:
                    break
                if one.turn is None:
                    if not left[job]:
                        continue
                    left[job] -= 1
                    turns.append(pilot.hand_over(job, one.task["id"], None, "program",
                                                 _why(one, now), db=db))
                places -= 1
            for job in due:
                self._say_full(db, job, now)
        return turns

    def _said_full(self, job: str) -> autopilot.NotYet | None:
        """What was said last of a day in which nothing more was taken."""
        said = self._kept(f"autopilot-full:{job}")
        return autopilot.NotYet(*said) if said else None

    def _say_full(self, db, job: str, now: float) -> None:
        """Say that no more is taken by itself today, where something waits for the next day. `take`
        looks no more at the job after that until then, so it is said once."""
        full, waits = self._full(job, now), len(self._due(job))
        if full and waits:
            self._put(db, f"autopilot-full:{job}", full)
            self.store.autopilot.say(job, now, "held", None, f"{full.why}, and {waits} "
                                     f"{'waits' if waits == 1 else 'wait'} for tomorrow", db=db)


def _key(job: str) -> str:
    return f"autopilot-takes:{job}"


def _ranked(urgency: str, size: str, by: str | None = None) -> str:
    """How urgent and how large a task is and by when it is due, in the words of the log."""
    return f"priority {urgency}, size {size}{f', by {by}' if by else ''}"


def _why(one: Waits, now: float) -> str:
    """Why a task is taken, and what gave it its place, in the words of the log."""
    does = "do it" if promises.is_one(one.task) or one.task["to_do"] else "find out what is missing"
    return (f"{LOOKED} {does} without you "
            f"({_ranked(one.urgency(now), _size(one.task), one.task['deadline'])})")
