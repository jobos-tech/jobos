"""What the person is told of the work of their agent (`jobos.server.autopilot`), and when.

A question, and a step for which the agent asks their yes, are told at once, because the agent
stands still until they answer. Three such messages may go within three minutes. What comes after
them in that time waits, and goes in one message.

What is done and what ended badly needs nobody at once, and is worth no sound. `hermes send` knows
no message without one, so it stands in a line under the next message that goes. What is no work for
an agent stands in the list alone. That nothing begins is told once, with how many tasks wait:
because the account of the agent's model is used up, or because the tasks of the day are taken.

The server writes all of it from what is stored, as it does the message about a reply
(`jobos.server.telling`), and it goes the same way. The only words of the agent in it are the texts
of its outcome, each as a quotation. A reply that the agent wrote is a reply like any other. The
message about it, and one about what a look found, says what the agent did at the task before
(`came`).

JobOS's bot tells of a turn with its card there (`for_the_bot`), and can do so without a sound.

What was told is noted at the turn: `told`, what became of the message, `told_at`, when it was given
out for the first time, and `tells`, how often it was. Whatever is told once of the job stands in
`meta` as `autopilot-told:` and the job.
"""

from __future__ import annotations

import json
import sqlite3
from typing import Iterable

from jobos.server import autopilot, clock, rests, telling
from jobos.server.clock import Clock

MESSAGES = 3
"""How many messages with a question go within `telling.TOGETHER` seconds."""

ANSWER = "Answer {} on the page of JobOS, under Autopilot."

NO_NEWS = ("busy",)
"""The words of `autopilot.RESTS` of which nobody is told, because they pass within minutes."""


# What waits to be told

def _goes(turn: sqlite3.Row, now: float) -> bool:
    """Whether a message about a turn can go: none was given out, or it could not be sent and its
    time has come again. The times count from the first one."""
    return turn["told_at"] is None or (
        turn["told"] == "failed" and turn["tells"] <= len(telling.AGAIN)
        and now - turn["told_at"] >= sum(telling.AGAIN[:turn["tells"]]))


def _ripe(store, job: str, now: float) -> tuple[list[sqlite3.Row], list[sqlite3.Row]]:
    """The turns of which the person can be told now: those that ask something, and those that need
    nobody. One is not among the second whose task a message about a look or a reply tells."""
    turns = [turn for turn in store._all(
        "SELECT * FROM autopilot_turns WHERE job = ? AND COALESCE(over_at, lost_at) > ? "
        "AND (how = 'done' OR settled_at IS NULL AND (how IN ('needs', 'late', 'silent', 'failed') "
        "OR lost_at IS NOT NULL)) ORDER BY id", (job, now - telling.KEPT)) if _goes(turn, now)]
    others = _told_by_a_look(store, job, now) if turns else ()
    return ([turn for turn in turns if turn["how"] == "needs"],
            [turn for turn in turns if turn["how"] != "needs" and turn["task"] not in others])


def _told_by_a_look(store, job: str, now: float) -> Iterable[int]:
    """The tasks of which a message about a look or a reply is still to tell, now or later."""
    return telling._about(store, job, [look for look in store._all(
        "SELECT * FROM looks WHERE job = ? AND ended > ? AND how = 'stored' ORDER BY id",
        (job, now - telling.KEPT)) if look["told"] is None
        or look["told"] == "failed" and look["tells"] <= len(telling.AGAIN)])


def asked(store, job: str) -> set[int]:
    """The tasks about which the agent asks something, which no message about a look tells: whoever
    answered that one would answer an agent that knows nothing of the turn. One for which another
    agent has written a reply since is not among them."""
    return {turn["task"] for turn in store._all(
        "SELECT u.task FROM autopilot_turns u JOIN tasks t ON t.id = u.task WHERE u.job = ? "
        "AND u.how = 'needs' AND u.settled_at IS NULL AND t.state != 'ready'",
        (job,))} if store.autopilot.is_on(job) else set()


def _enough(store, job: str, now: float) -> bool:
    """Whether as many messages with a question went lately as may go."""
    [count] = store._one(
        "SELECT COUNT(DISTINCT told_at) FROM autopilot_turns WHERE job = ? AND how = 'needs' "
        "AND told_at > ?", (job, now - telling.TOGETHER))
    return count >= MESSAGES


def _told(store, job: str) -> dict:
    """What the person was told of the job as a whole: `rests`, since when it rested then, and
    `full`, the day that was full."""
    row = store._one("SELECT value FROM meta WHERE key = ?", (f"autopilot-told:{job}",))
    return json.loads(row["value"]) if row else {}


def _held(store, job: str, by: Clock, now: float) -> tuple[dict, list[str]]:
    """Why nothing begins, where the person was not told of that yet: what is to be noted, and a
    sentence about each."""
    pilot, told, news, says = store.autopilot, _told(store, job), {}, []
    rests, waits = pilot.rests(job), len(store.taking.line(job, now))
    if rests and pilot.resting(job, now) and rests["why"] not in NO_NEWS \
            and rests["when"] != told.get("rests") and waits:
        news["rests"] = rests["when"]
        again = "" if rests["until"] is None else \
            f" JobOS tries again {_at(rests['until'], by, now)}."
        says.append(f"{autopilot.RESTS[rests['why']][1]}, so "
                    f"{'one task waits' if waits == 1 else f'{waits} tasks wait'}.{again}")
    full, due = store.taking._full(job, now), len(store.taking._due(job))
    if full and due and list(full) != told.get("full"):
        news["full"] = list(full)
        says.append(f"your agent {full.why.removeprefix('it ')}, and {due} "
                    f"{'waits' if due == 1 else 'wait'} for tomorrow. What you hand to it or put "
                    "first does not wait.")
    return {**told, **news} if news else {}, says


# The message

def _at(moment: float, by: Clock, now: float) -> str:
    day = telling._near(by.date(moment), by.date(now))
    return f"{f'on {day} ' if day else ''}at {by.written(moment, '%H:%M')}"


def came(store, job: str, task: int) -> dict | None:
    """What came of the last turn at a task, for a message about that task: the number of the
    `turn`, the sentence that `says` it, `at` which time, and the `words` of the agent, each with
    what it is about. None where no agent was at it, and where a message has nothing to say of it:
    the turn goes on or asks something, the person has stopped it, or it wrote a reply alone."""
    row = store._one("SELECT * FROM autopilot_turns WHERE job = ? AND task = ? "
                     "ORDER BY id DESC LIMIT 1", (job, task))
    if row is None or row["state"] != "over" and row["lost_at"] is None \
            or row["how"] in ("needs", "stopped", "draft"):
        return None
    return _of(store, job, row)


def _of(store, job: str, turn: sqlite3.Row) -> dict:
    shown = store.autopilot.shown(job, turn["id"])
    return {"turn": turn["id"], "says": shown["says"], "at": shown["at"],
            "words": _said(store, job, turn)}


def _said(store, job: str, turn: sqlite3.Row) -> list[tuple[str, list[str]]]:
    """The words of the agent in a turn, each with what it is about, without what is secret in
    them. An outcome was held against that before it was stored. The last words of an agent that
    ended without one were not."""
    known = rests.secrets(store, job)
    return [(about, rests._cleaned(words, known)) for about, words in autopilot._its(turn)]


def said(store, job: str, turn: int) -> list[tuple[str, list[str]]]:
    """The same with what JobOS did not let the agent do in that turn."""
    pilot = store.autopilot
    return [*_said(store, job, pilot._turn(job, turn)),
            *((one["about"], one["words"]) for one in pilot._refused(turn))]


def lines(came: dict, by: Clock, now: float) -> list[str]:
    """The same as the lines of a message."""
    at = "" if came["at"] is None else telling._when(came["at"], by, now)
    return [came["says"].replace("{at}", at),
            *(f"{about}: {', '.join(map(telling._quoted, words))}" for about, words in
              came["words"])]


def beside(words: str, most: int | None = None) -> str:
    """What stands behind a line of the log: the `words` of the look on which it rests, or with
    `most` so many characters of them. Nothing where it has none (`Autopilot.log`)."""
    return f" Your agent says why: {telling._quoted(words, most)}" if words else ""


def _questions(store, job: str, turns: list[sqlite3.Row], by: Clock, now: float) \
        -> list[list[str]]:
    """The questions of these turns: each whole, with who asked what, or as a list where that is
    more than somebody reads on a telephone."""
    tasks = [telling._clean(store, job, store.tasks.task(job, turn["task"])) for turn in turns]
    blocks: list[list[str]] = []
    for turn, task in zip(turns, tasks):
        blocks += [[telling.APART]] if blocks else []
        blocks += [telling._head(store.job(job), task, by, now), [
            *lines(_of(store, job, turn), by, now),
            *(["Nothing of it happens before you say yes."] if turn["step"] else [])]]
    if len(turns) > telling.FEW or len(turns) > 1 \
            and telling._size(telling._joined(blocks)) > telling.SHORT:
        blocks = [_list(f"{job}: your agent asks you {len(turns)} things.", [
            f"{_whose(task)} {telling._quoted(turn['question'], telling.FIRST)}"
            f"{' It needs your yes.' if turn['step'] else ''}"
            for turn, task in zip(turns, tasks)])]
    return [*blocks, [ANSWER.format("it" if len(turns) == 1 else "them")]]


def _list(head: str, said: list[str]) -> list[str]:
    more = len(said) - telling.LISTED
    return [head, *said[:telling.LISTED], *([f"and {more} more"] if more > 0 else [])]


def _whose(task: dict) -> str:
    """The number of a task and who asked it, as a line begins that is about it."""
    name = telling._line(task["author"], telling.LINE)
    return f"{task['id']}  {name}:" if name else f"{task['id']} "


def _ended(store, job: str, turns: list[sqlite3.Row], by: Clock, now: float) -> list[str]:
    """What ended without a question, a line for each."""
    return _list("Since the last message:", [" ".join([
        _whose(store.tasks.task(job, turn["task"])), *lines(_of(store, job, turn), by, now)])
        for turn in turns])


def due(store, job: str, now: float) -> dict | None:
    """The message about the work of the agent that goes to the person now, or None, as
    `telling.due` gives one about a look. `turns` are those of which it tells, and `held` is what it
    says of the job. Whoever hands it out notes both (`given`)."""
    if not store.autopilot.is_on(job) or _enough(store, job, now):
        return None
    by, (asks, ended) = clock.of(store, job), _ripe(store, job, now)
    held, says = _held(store, job, by, now)
    if not asks and not says:
        return None
    parts = [_questions(store, job, asks, by, now)] if asks else []
    parts += [[[f"{one[0].upper()}{one[1:]}" if parts or at else f"{job}: {one}"
                for at, one in enumerate(says)]]] if says else []
    parts += [[_ended(store, job, ended, by, now)]] if ended else []
    first, *more = parts
    blocks = [*first, *(block for part in more for block in ([telling.APART], *part))]
    return {"looks": [], "turns": [turn["id"] for turn in (*asks, *ended)], "held": held,
            **telling.in_pieces(job, blocks)}


def for_the_bot(store, job: str, now: float, since: float) -> dict | None:
    """What JobOS's bot tells the person now, or None: the numbers of the tasks about which the
    agent `asks` something, those of the tasks at which it `ended`, and the sentences that it `says`
    of the job. The bot can send a message without a sound, so what is done waits there for no
    other message. What came before `since`, when the bot was connected, is not told. Like
    `for_the_icon` this notes itself that the person is told."""
    if not store.autopilot.is_on(job):
        return None
    with store.transaction() as db:
        asks, ended = ([turn for turn in turns if (turn["over_at"] or turn["lost_at"]) >= since]
                       for turns in _ripe(store, job, now))
        asks = [] if _enough(store, job, now) else asks
        held, says = _held(store, job, clock.of(store, job), now)
        if not asks and not ended and not says:
            return None
        note(db, job, [turn["id"] for turn in (*asks, *ended)], "bot", now)
        _keep(db, job, held)
    return {"asks": [turn["task"] for turn in asks], "ended": [turn["task"] for turn in ended],
            "says": [f"{one[0].upper()}{one[1:]}" for one in says]}


def for_the_icon(store, db: sqlite3.Connection, job: str, now: float) -> list[int]:
    """The numbers of the tasks about which the agent asks something, for a notice of JobOS's icon,
    and note that it names them. The icon says no word of a chat, and nothing of what is done."""
    asks = _ripe(store, job, now)[0] if store.autopilot.is_on(job) else []
    note(db, job, [turn["id"] for turn in asks], "here", now)
    return sorted(turn["task"] for turn in asks)


# What was told

def given(db: sqlite3.Connection, job: str, tell: dict, now: float) -> dict:
    """Note what a message tells of the autopilot that is handed out now. -> the message as whoever
    sends it is given it."""
    note(db, job, tell.get("turns", ()), "given", now)
    _keep(db, job, tell.get("held"))
    return {key: value for key, value in tell.items() if key != "held"}


def _keep(db: sqlite3.Connection, job: str, held: dict | None) -> None:
    """Note what the person is told of the job as a whole, where that is news (`_held`)."""
    if held:
        db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                   (f"autopilot-told:{job}", json.dumps(held)))


def note(db: sqlite3.Connection, job: str, turns: Iterable[int], told: str, now: float) -> None:
    """Note that the person is told of these turns, and how: `given` to an agent that sends it,
    `bot`, by JobOS's own, or `here`, by the icon."""
    db.executemany("UPDATE autopilot_turns SET told = ?, told_at = COALESCE(told_at, ?), "
                   "tells = tells + 1 WHERE job = ? AND id = ?",
                   [(told, now, job, turn) for turn in turns])


def reported(db: sqlite3.Connection, job: str, turns: Iterable[int], sent: bool) -> list[int]:
    """Note what became of a message about these turns. -> those of which one was given out."""
    return [turn for turn in turns if db.execute(
        "UPDATE autopilot_turns SET told = ? WHERE job = ? AND id = ? AND told = 'given'",
        ("sent" if sent else "failed", job, turn)).rowcount]
