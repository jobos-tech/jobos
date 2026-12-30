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

The table `looks` has a row for each look. It holds numbers and times, and no word of anybody.
"""

from __future__ import annotations

import sqlite3
from dataclasses import dataclass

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
CREATE INDEX IF NOT EXISTS looks_by_job ON looks (job, id);
"""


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
    if (job["since"] is None or task["filed"] < job["since"]
            or now - task["filed"] > numbers.recent):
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


def _held_up(chat: dict, job: dict, now: float, numbers: Numbers) -> str | None:
    """Why nobody can take a look now: no agent asks for work, or others are at work."""
    if not _within(job["asked"], now, numbers.asked):
        return "nobody"
    if job["busy"] >= numbers.at_once or chat["busy"]:
        return "busy"
    return None


def _less(moment: float | None, now: float, seconds: float) -> bool:
    """Whether something was less than so many seconds ago."""
    return moment is not None and now - moment < seconds


def _within(moment: float | None, now: float, seconds: float) -> bool:
    """Whether something was at most so many seconds ago. What lies further ahead than that says
    nothing: the server's clock was put back, and nobody knows until the next time."""
    return moment is not None and abs(now - moment) <= seconds
