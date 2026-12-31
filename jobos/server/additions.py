"""A message that adds to a task which the agent has, or has done.

Somebody asks for something, and an hour later they write again: an answer, a correction, or one
thing more. That is a task of its own at first, and handed over it would get a reply of its own.
Where the agent says that it adds to another task (`jobos.server.sorting`), the message becomes a
part of that one, and a turn of that one brings it to the chat that knows the matter. A task that
was done is open again with it.

- Nothing is pushed into a turn that runs. The message waits for its end, and so it does while an
  answer of the person waits. A turn that has not begun yet takes the message along.
- A message adds to a task of its own conversation alone. There is one reply to both, and it goes
  into one chat. What somebody writes elsewhere can belong to the same workstream, as a task of its
  own.
- A message adds to what the agent has, to what came back and awaits the person, and to what was
  answered or done within `LATELY` (`takes`). What the person has taken for themselves stays theirs.
- The person says of a task that it is not for their agent (`Taking.keep`). What adds to that is not
  for it either: where the autopilot took the message by itself, it leaves it to the person, with
  that reason. A message that they hand over themselves is worked, as a task of its own.
- What came back until then, a reply or a question, needs nothing of the person any more. It is
  shown with the new turn (`told`), and a stop gives the reply back.
- The message can change what the person has said yes to. So it comes with a new turn, for which no
  yes from before holds (`Autopilot._yeses`).
"""

from __future__ import annotations

import sqlite3

from jobos.server import autopilot, changes, chores, taking
from jobos.server.autopilot import NotYet
from jobos.server.refused import Refused

LATELY = 14 * 24 * 3600.0
"""For how many seconds after a task was done or answered a message can add to it."""

MOST = 5
"""How many tasks the agent can choose from, the newest ones."""

TABLES = """
CREATE TABLE IF NOT EXISTS autopilot_adds (
    task INTEGER PRIMARY KEY REFERENCES tasks(id),  -- that of the message
    job  TEXT NOT NULL REFERENCES jobs(slug),
    of   INTEGER NOT NULL REFERENCES tasks(id),     -- the task to which it adds
    turn INTEGER REFERENCES autopilot_turns(id)     -- which brings it there, NULL until then
);
CREATE INDEX IF NOT EXISTS autopilot_adds_by_turn ON autopilot_adds (turn);
"""

NEW = ("New in the quotation of the task since your last turn at it: {tasks}. That answers, "
       "corrects or adds to what you had. Go on from what you did, and let one reply be for all of "
       "it.")
ASKED = ("The person has not answered what you asked them last. Ask it again where it still "
         "matters.")
"""What the text of a turn says of the messages that it brings, which are named by their tasks."""

_DONE = ("done", "sent", "answered", "own_words")
"""Why a task is off the list that was done or answered, as `jobos.server.tasks` names it."""


def install(connection: sqlite3.Connection) -> None:
    """Create the table in the file that `connection` has open. Safe to run again."""
    for statement in filter(None, map(str.strip, TABLES.split(";"))):
        connection.execute(statement)


class Additions:
    """The messages of one server that add to a task. `store` is its records, and what this reads of
    them within a transaction is a part of that."""

    def __init__(self, store):
        self.store = store

    # To what a message can add

    def takes(self, job: str, task: int) -> list[dict]:
        """The tasks to which the message of a `task` can add, the newest `MOST`: the number of each
        as `task`, and how it `stands`, in words to the agent. Each has its place already, and none
        waits for a later time. What is not for the agent is among them only for a message that the
        autopilot took by itself."""
        row, now = self.store.tasks._found(job, task), self.store.clock()
        if chores.no_reply(row):
            return []
        by_itself = self.store._one("SELECT 1 FROM autopilot_turns WHERE task = ? "
                                    "AND state = 'waits' AND way = 'program'", (task,)) is not None
        rows = self.store._all(
            "SELECT u.*, t.id AS number, t.state AS is_now, t.why, "
            f"COALESCE(t.closed_at, t.aside_at) AS off, {taking.KEPT} AS theirs, "
            "(SELECT state FROM drafts WHERE task = t.id ORDER BY id DESC LIMIT 1) AS reply "
            "FROM tasks t LEFT JOIN autopilot_turns u ON u.id = (SELECT MAX(id) "
            "FROM autopilot_turns WHERE task = t.id) WHERE t.job = ? AND t.source = ? "
            "AND t.conversation = ? AND t.id != ? AND t.part_of IS NULL ORDER BY t.message DESC",
            (job, row["source"], row["conversation"], task))
        found = [{"task": one["number"], "stands": says} for one in rows
                 if (says := _stands(one, now))
                 and (by_itself if one["theirs"] else
                      not self.store.later.not_yet(job, one["number"])
                      and self.store.workstreams.place(job, one["number"]))]
        return found[:MOST]

    # What becomes of it

    def adds(self, db: sqlite3.Connection, turn: sqlite3.Row, to: int | None,
             now: float) -> int | None:
        """Keep that the message whose own `turn` waits adds to the task `to`, until it is brought
        there. -> the number of the task to which that comes: what adds to a message that waits
        itself adds to the same task as that one. None where the task is not for the agent, and so
        neither is the message. Raises `Refused`, 404 `no_task`, for one to which it cannot."""
        if to not in [one["task"] for one in self.takes(turn["job"], turn["task"])]:
            raise Refused(404, "no_task", "No task of that number stands in the list of the tasks "
                                          "from the same chat.")
        if self._is_theirs(db, turn, to, now):
            return None
        of = self.waits_for(to) or to
        db.execute("INSERT OR REPLACE INTO autopilot_adds (task, job, of) VALUES (?, ?, ?)",
                   (turn["task"], turn["job"], of))
        return of

    def _is_theirs(self, db: sqlite3.Connection, turn: sqlite3.Row, of: int, now: float) -> bool:
        """Leave a message to the person whose own `turn` waits, where the task `of` to which it
        adds is not for their agent. -> whether that is so."""
        pilot = self.store.autopilot
        if not self.store.taking.is_kept(of):
            return False
        pilot._stopped(db, turn, now, f"it adds to task {of}, which you said is not for your agent",
                       "left")
        pilot._back(db, turn, now)
        self.store.taking.keeps(db, turn["job"], turn["task"], now)
        return True

    def waits_for(self, task: int) -> int | None:
        """The number of the task to which a message is to be brought still, or None."""
        row = self.store._one("SELECT of FROM autopilot_adds WHERE task = ? AND turn IS NULL",
                              (task,))
        return row and row["of"]

    def not_yet(self, task: int) -> NotYet | None:
        """Why the task of a message is given to no chat by itself, or None for every other task."""
        to = self.waits_for(task)
        return NotYet(f"it adds to task {to}") if to else None

    @staticmethod
    def leaves(db: sqlite3.Connection, task: int) -> None:
        """Forget that a message is to be brought to another task: it is worked by itself."""
        db.execute("DELETE FROM autopilot_adds WHERE task = ? AND turn IS NULL", (task,))

    def look(self) -> None:
        """Bring every message to its task that can be brought now, in the order in which they were
        handed over."""
        if self._waiting():
            with self.store.transaction() as db:
                for turn in self._waiting():
                    self._bring(db, turn, self.store.clock())

    def _waiting(self) -> list[sqlite3.Row]:
        """The turns of the messages that are to be brought to the task `of`, once their own time
        has come."""
        return [turn for turn in self.store._all(
            "SELECT u.*, a.of FROM autopilot_adds a JOIN autopilot_turns u ON u.task = a.task "
            "WHERE a.turn IS NULL AND u.state = 'waits' ORDER BY u.asked_at, u.id")
            if self.store.autopilot.is_on(turn["job"])
            and not self.store.later.not_yet(turn["job"], turn["task"])]

    def _bring(self, db: sqlite3.Connection, turn: sqlite3.Row, now: float) -> None:
        """Bring the message whose own `turn` waits to the task `of`, unless that is at work. Where
        it can add to that one no more, it stays a task of its own, or the person's."""
        pilot, job, task, of = self.store.autopilot, turn["job"], turn["task"], turn["of"]
        if of not in [one["task"] for one in self.takes(job, task)]:
            self.leaves(db, task)
            return
        if self._is_theirs(db, turn, of, now):
            return
        still, takes_it = pilot._open_turns(db, of), None
        for one in still:
            if one["state"] == "waits" and one["answers"] is None:
                takes_it = one
            elif one["state"] != "over":
                return
        for one in still:
            if one["state"] == "over":
                pilot._settle(db, one, now)
        pilot._over(db, turn, "joined", now, settled=True)
        db.execute("UPDATE autopilot_turns SET ended = ? WHERE id = ?", (now, turn["id"]))
        self.store.tasks.join(db, of, [task], now)
        if takes_it is not None:
            brings = takes_it["id"]
            db.execute("UPDATE autopilot_turns SET words = ? WHERE id = ?",
                       ("\n\n".join(filter(None, (takes_it["words"], turn["words"]))), brings))
        else:
            brings = pilot._made(db, job, of, turn["way"], turn["words"], now)
            db.execute("UPDATE autopilot_turns SET asked_at = ? WHERE id = ?",
                       (turn["asked_at"], brings))
        db.execute("UPDATE autopilot_adds SET turn = ? WHERE task = ?", (brings, task))
        pilot.say(job, now, "joined", task, f"it is a part of task {of} from now on, and goes on "
                  f"in turn {brings}", turn=brings, db=db)
        changes.made(db, now, "program", "task_joined", job, f"{of} and {task}")

    # What is said of it

    def _brought(self, turn: sqlite3.Row) -> list[sqlite3.Row]:
        """The tasks of the messages that a turn brings, in the order in which they were written."""
        return self.store._all("SELECT t.* FROM autopilot_adds a JOIN tasks t ON t.id = a.task "
                               "WHERE a.turn = ? AND t.part_of = ? ORDER BY t.message",
                               (turn["id"], turn["task"]))

    def _before(self, turn: sqlite3.Row) -> list[sqlite3.Row]:
        """The turns before this one that have begun, at the same task or at what is a part of it
        by now, the oldest first."""
        return self.store._all(f"SELECT * FROM autopilot_turns WHERE task IN {autopilot.ITS} "
                               "AND id < ?2 AND began IS NOT NULL ORDER BY id",
                               (turn["task"], turn["id"]))

    def beside(self, turn: sqlite3.Row) -> list[str]:
        """What the text of a turn says of the messages that are new since the agent was at the
        task, where it was: those that the turn brings, and the message that leads the task where
        the agent was at a part of it alone. A look has said of that one that it asks for the same
        once more."""
        before = self._before(turn)
        if not before or not (new := [
                number for number in (turn["task"], *(one["id"] for one in self._brought(turn)))
                if number not in {one["task"] for one in before}]):
            return []
        return [NEW.format(tasks=", ".join(map(str, new))),
                *([ASKED] if before[-1]["how"] == "needs" else [])]

    def told(self, turn: sqlite3.Row) -> tuple[str, float, list[dict]] | None:
        """What the person is shown of the messages that a turn brings, until something came of it:
        a sentence on who wrote again and how the turn stands, the time at which they wrote for its
        `{at}`, and what had come back until then, as the `details` of a turn. None for every other
        turn. The sentence is empty where the turn waits and runs no more."""
        brought = self._brought(turn)
        if not brought or turn["how"] in autopilot._OUTCOMES:
            return None
        last, before = brought[-1], next(reversed(self._before(turn)), None)
        who = autopilot._one_line(last["author"]) or "Somebody"
        stands = {"running": "Your agent looks at it now.",
                  "waits": f"It waits: {turn['held']}." if turn["held"] else
                           "Your agent looks at it next."}.get(turn["state"])
        reply = self.store._one(
            "SELECT text FROM drafts WHERE task = ? AND state = 'superseded' AND gone_at IS NULL "
            "AND replaced_at >= ? ORDER BY id DESC LIMIT 1",
            (turn["task"], turn["asked_at"]))
        until_then = [("Its reply until then", reply and reply["text"]),
                      ("It had asked", before and before["question"]),
                      ("It had done", before and before["what"])]
        return (stands and f"{who} wrote again at {{at}}. {stands}" or "",
                int(last["message"]) / 1000,
                [{"about": about, "words": [words]} for about, words in until_then if words])


def _stands(one: sqlite3.Row, now: float) -> str:
    """How a task stands to which a message can add, in words to the agent, or nothing where none
    can. `one` is its last turn, if there was one, with the state in which the task `is_now`, `why`
    and since when it is `off` the list, whether the person said that it is `theirs`, and with the
    state of its newest `reply`."""
    state, came = one["is_now"], one["how"] in ("done", "draft")
    off = state in ("closed", "aside")
    lately = off and one["why"] in _DONE and now - one["off"] <= LATELY
    if one["theirs"]:
        return "the person does it themselves" if lately or not off else ""
    if one["id"] is None:
        return ""
    if state == "working" and one["state"] != "over":
        return "you are to do it"
    if state == "ready" and came:
        return "your reply to it waits for the person"
    if state == "yours" and one["how"] == "needs" and one["settled_at"] is None:
        return "you asked the person something about it"
    if state in ("yours", "waiting") and came and one["reply"] == "sent":
        return "your reply to it was sent"
    if lately and came:
        return "you did it"
    return ""
