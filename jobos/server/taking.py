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
- a message of which nothing tells that it is for the person (`addressing.certain`), and what
  stands in a chat of which they want nothing;
- what an agent has made, and what an agent was at already.

A task that is due is handed over as the person does it, with `program` as its way, at the moment at
which there is a place for it (`Taking.take`). Until then it is the person's, and whatever they do
with it goes first.

The table has a row for each task that was filed or looked at while this mattered. A job without the
autopilot has none.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Any, Callable

from jobos.server import autopilot, changes, promises, tasks
from jobos.server.refused import Refused

HANDED_OVER, BY_ITSELF = "handed-over", "by-itself"
WAYS = {HANDED_OVER: "only what you hand to it",
        BY_ITSELF: "by itself what is work for your agent, from now on"}
"""What the autopilot of a job takes, each way with the words of the log."""

SAID = ("agent", "agent_why")
"""What a look says of a task beside its result, by the keys with which it is stored: whether an
agent could do it without the person, `yes` or `no`, and why, in a sentence."""

WHY = 200
"""How many characters of that sentence are kept."""

REASONS = {
    "old": "it is from before the autopilot took tasks by itself",
    "made": "an agent has made it",
    "worked": "your agent was at it already",
    "yours": "you have done something with it yourself",
    "no_chat": "you want nothing of its chat",
    "unsure": "nothing tells that its message is for you",
    "unsaid": "the look did not say whether an agent can do it",
    "person": "a look says that it takes you",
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
    left_at REAL                        -- when somebody else than a look did something with it
);
CREATE INDEX IF NOT EXISTS autopilot_tasks_by_job ON autopilot_tasks (job);
"""

HELD = "EXISTS (SELECT 1 FROM autopilot_tasks a WHERE a.task = t.id AND a.reason != '')"
"""Whether there are words of a look here about the task `t` (`jobos.server.forgetting`)."""

_THEIRS = ("yours", "waiting", "working", "ready")
"""The states into which somebody brings a task by doing something with it. What is set aside or
closed comes back by one of these."""

_WORK = ("t.state IN ('yours', 'ready') AND t.part_of IS NULL AND t.to_do || t.missing != ''")
"""Whether a task `t` is the person's and has something to do."""


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


def standing(task: Any, since: float) -> str:
    """Whether a task that is the person's and has something to do (`_WORK`) is taken by itself:
    `due`, or the first of `REASONS` that fits.

    `task` has the columns of the task and those of its row here, the `follow` of its conversation
    and in `turns` how many turns there were at it. `since` is from when on tasks are taken."""
    promised = promises.is_one(task)
    if task["filed_at"] <= since:
        return "old"
    if not promised and task["source"] not in tasks.SOURCES:
        return "made"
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
    return pilot.waiting(job)


class Taking:
    """What the autopilot takes by itself on one server. `store` is its records. What takes `db` is
    a part of the transaction of its caller."""

    def __init__(self, store):
        self.store = store

    # The way

    def settings(self, job: str) -> dict:
        """What the autopilot of a job `takes`, one of `WAYS`, and `since` when it takes tasks by
        itself, or None."""
        row = self.store._one("SELECT value FROM meta WHERE key = ?", (_key(job),))
        return {"takes": HANDED_OVER, "since": None, **(json.loads(row[0]) if row else {})}

    def by_itself(self, job: str) -> bool:
        """Whether the autopilot of a job is on and takes tasks by itself."""
        return self.settings(job)["takes"] == BY_ITSELF and self.store.autopilot.is_on(job)

    def set(self, job: str, takes: str) -> dict:
        """Set what the autopilot of a job takes, and return what `settings` gives then. By itself
        it takes what is filed from this moment on. Only the command of the terminal calls this.
        Raises `Refused` for what is no way."""
        if not isinstance(takes, str) or takes not in WAYS:
            raise Refused(400, "bad_request", f"The autopilot takes {' or '.join(WAYS)}.")
        with self.store.transaction() as db:
            if takes != self.settings(job)["takes"]:
                now = self.store.clock()
                self._keep(db, job, takes, now)
                changes.made(db, now, "command", "setting_set", job,
                             f"the way of the autopilot to {takes}")
                self.store.autopilot.say(job, now, "takes", None, f"{WAYS[takes]}, as you set it "
                                         "with a command", db=db)
        return self.settings(job)

    def switched(self, db, job: str, now: float) -> None:
        """The autopilot of a job was switched on or off. What was filed until now is left to the
        person."""
        self._keep(db, job, self.settings(job)["takes"], now)

    @staticmethod
    def _keep(db, job: str, takes: str, now: float) -> None:
        db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)", (_key(job), json.dumps(
            {"takes": takes, "since": now if takes == BY_ITSELF else None})))

    def told(self, job: str) -> dict:
        """What the person sees of a job: what `Autopilot.told` gives, and what it `takes`."""
        return {**self.store.autopilot.told(job), "takes": self.settings(job)["takes"]}

    # What is known of a task

    def filed(self, db, job: str, task: int, certain: Callable[[], bool]) -> None:
        """The message of a task was filed or edited. `certain` says whether something tells that
        it is for the person."""
        if self.by_itself(job):
            self._note(db, job, task, certain=certain())

    def judged(self, db, job: str, task: int, said: dict, now: float) -> None:
        """A look has stored something of a task: `agent`, True, False or None, and the reason
        under `why`. What is left to the person leaves a line in the log."""
        if not self.store.autopilot.is_on(job):
            return
        self._note(db, job, task, agent=said["agent"], reason=said["why"], said_at=now)
        if self.by_itself(job):
            for word in self._standings(job, "t.id = ?", task).values():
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

    def of(self, task: int) -> sqlite3.Row | None:
        """A task with its row here, as `standing` takes it, or None where it has no row."""
        return next(iter(self._rows("a.task = ?", (task,))), None)

    def _rows(self, which: str, values: tuple) -> list[sqlite3.Row]:
        return self.store._all(
            "SELECT t.*, a.certain, a.said_at, a.agent, a.reason, a.left_at, c.follow, "
            "(SELECT COUNT(*) FROM autopilot_turns u WHERE u.task = t.id) AS turns "
            "FROM autopilot_tasks a JOIN tasks t ON t.id = a.task LEFT JOIN conversations c "
            "ON c.job = t.job AND c.source = t.source AND c.id = t.conversation "
            f"WHERE {which} ORDER BY t.filed_at, t.id", values)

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

    # Taking

    def due(self, job: str) -> list[int]:
        """The tasks of a job that are taken next, in their order."""
        return [task for task, word in self._standings(job, "a.job = ?", job).items()
                if word == "due"] if self.by_itself(job) else []

    def _standings(self, job: str, which: str, value: Any) -> dict[int, str]:
        """How it stands (`standing`) with each task with something to do, by its number and in
        their order."""
        since = self.settings(job)["since"]
        return {task["id"]: standing(task, since)
                for task in self._rows(f"{which} AND {_WORK}", (value,))}

    def jobs(self) -> list[str]:
        """The jobs of which a task is due."""
        return [row["slug"] for row in self.store._all("SELECT slug FROM jobs ORDER BY slug")
                if self.due(row["slug"])]

    def take(self, now: float | None = None) -> list[int]:
        """Hand over the tasks that are due and for which there is a place now, in every job. -> the
        numbers of their turns. A turn that waits already has the place first. Where nothing is due
        this writes nothing."""
        now = self.store.clock() if now is None else now
        pilot, turns = self.store.autopilot, []
        for job in self.jobs():
            if pilot.resting(job, now):
                continue
            with self.store.transaction() as db:        # what anybody did meanwhile holds
                places = pilot.free(now) - self._waiting(now)
                for task in self.due(job)[:max(0, places)]:
                    turns.append(pilot.hand_over(job, task, None, "program", _why(self.of(task)),
                                                 db=db))
        return turns

    def _waiting(self, now: float) -> int:
        """How many turns wait for nothing but a place, those of all jobs."""
        pilot = self.store.autopilot
        return sum(not turn["held"] for job in pilot.jobs()
                   if pilot.is_on(job) and not pilot.resting(job, now)
                   for turn in pilot.waiting(job))


def _key(job: str) -> str:
    return f"autopilot-takes:{job}"


def _why(task: Any) -> str:
    """Why a task is taken, in the words of the log."""
    return "a look says that an agent can " + ("do it" if task["to_do"] else
                                               "find out what is missing")
