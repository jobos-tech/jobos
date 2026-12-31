"""How good the replies were that the agent of a job drafted, in numbers.

`counted` reads them from the records and changes nothing there. What it gives are counts, seconds
and shares, and no word or name of anybody, so that a person can hand them to somebody else.

Each thing counts by its own moment: a message by when it was sent, a look by when it was handed out
first or was asked for, a reply by when it was written, and a request to a model by when it ended.
What became of it counts whenever that was. A reply from the last evening that was sent on the next
morning is one that was sent.

The records keep how a task stands and not each way on which it came there. So some of it is told
from what is left:

- What a look said of a task without a reply is known by the task, and by the first thing that
  somebody did with it since (`_said`). Whether something was missing or to be done is one number,
  because the next result takes away what was missing.
- An answer to a message that was set aside leaves no trace at its task, unless it quotes the
  message. So a message is also taken for answered where the next one of its chat is the person's
  and came soon (`_answered`).
- A message that a rule left out and that the person brought back has lost the word of the rule. It
  counts as one that was meant for them.

What cannot be known is None. The numbers of a reply stay when its words are taken out
(`jobos.server.forgetting`), but for two: which of its words stood in none of its sources, and how
long it takes to read. These two are counted of the replies that have their words.
"""

from __future__ import annotations

import bisect
import collections
import itertools
import json
from operator import itemgetter
from pathlib import Path
from typing import Any, Callable, Iterable

from jobos import ring
from jobos.server import addressing, looks, tasks
from jobos.server.clock import Clock

WRITERS = ("look", "chat", "mcp", "autopilot")
"""Who writes the replies that are counted: a look, and an agent in a chat, with the person or at a
task that they handed to it. What a pass of another maker stores says nothing of this agent."""

GLANCE, LETTERS = 2, 25
"""Nobody has read a reply that they send within `GLANCE` seconds and one more for each `LETTERS`
characters."""

ANSWER = 3600
"""Within how many seconds of a message the person's next one in its chat is taken for the answer.
What they write there later is about something else more often than not, and after a word of thanks
it would say that somebody was wrong to leave it. A trial value."""

_LEFT_OUT = ("short", "not_named")
"""The words of the rules that leave a message out when it is filed (`jobos.server.addressing`)."""

_TOLD = ("given", "sent", "here", "bot")
"""What became of a message about a look that reached the person. One of which nobody reported
anything can have arrived."""


def counted(store: Any, job: str, first: int, last: int, by: Clock, state: Path | None) -> dict:
    """The numbers of a job from the moment `first` up to and not including `last`, in seconds since
    1970. `by` is the clock of the job, by which a day begins. `state` is the server's state
    directory, in which the newest requests to a model can still wait, or None where nobody knows
    it.

    `days`       on how many days somebody wrote to the person
    `messages`   `all` that others wrote, but for the chats of which the person wants nothing, and
                 `meant` for the person
    `short`      those that were left out because they asked nothing: `all`, and `answered`
    `not_named`  those that were left out because they were for others, in the same way
    `looks`      `all` that were handed out, `asked` for by the person among them, and what came of
                 them: a `reply`, something `open` (missing for a reply, or to be done), `no_reply`
                 needed, `given_up`, `overtaken` by the person, or nothing yet (`at_work`)
    `replies`    `all`, those written `in_a_chat` among them, and what became of them: sent
                 `as_written` or `changed`, `sent_back` for another one, `not_used`, `overtaken`
                 because the message was edited or deleted or the words of the reply were taken
                 out, and still `waiting` for the person, who has not used it so far
    `changed_by` the share of its words that half of the changed replies lost at the most, or None
    `sent_later` how many of those that were sent back were sent in a later version
    `no_reply`   the messages of which a look said that they need none: `all`, those that the person
                 `answered`, and those that they `brought_back`, each in one of the two at the most
    `loose`      the replies with a word that stood in none of their sources: `all`, those `changed`
                 before they were sent, and `of` how many replies this is known, or None
    `wrong`      the replies that the person called wrong: `all`, and those that they had `sent`
    `unread`     the replies that were sent before they could be read, `all`, and `of` how many
                 this is known, or None
    `seconds`    from a message to the moment at which the person was told of the reply: `half`
                 took so long at the most, and nine of ten as long as `most`, `of` how many. These
                 are the replies of looks that the rule began, to messages that came while the
                 person was there. None where there are none
    `tokens`     what the looks took of a model: `new` input, `output`, both together for `a_look`,
                 and `at_least` where a request came back without one of its counts. None where
                 nothing was counted
    """
    # In this order each row that another one names is read after it. What an agent wrote in a chat
    # has the row of a look too, without a try. A task can be something else than a message.
    handed = store._all("SELECT * FROM looks WHERE job = ? AND tries > 0 AND asked_at >= ? "
                        "AND asked_at < ? ORDER BY id", (job, first, last))
    drafts = store._all(
        f"SELECT *, LENGTH(text) AS letters FROM drafts WHERE job = ? AND created_at >= ? "
        f"AND writer IN {WRITERS} ORDER BY task, round, id", (job, first))
    its = {task["id"]: task for task in store._all(
        "SELECT id, source, conversation, message, version, filed_at, closed_at, aside_at, why, "
        "was, kept, missing || to_do != '' AS said, CASE aside_at WHEN filed_at THEN text END "
        "AS text FROM tasks WHERE job = ?", (job,)) if task["source"] in tasks.SOURCES}
    beside = _answered(store, job)
    answered = {number for number, task in its.items()
                if task["why"] == "answered" or _place(task) in beside}

    written = [_Reply(list(round), its[number]) for (number, _), round
               in itertools.groupby(drafts, key=itemgetter("task", "round"))]
    for reply, later in itertools.pairwise(written):
        reply.next = later if later.task is reply.task else None
    _told(store, job, first, written)
    replies = [reply for reply in written if reply.at < last]
    fates = collections.Counter(reply.fate() for reply in replies)
    came = _came_of(store, job, handed, its, written)
    needless = came["needless"]
    return {
        **_messages(its.values(), answered, first, last, by),
        "looks": {"all": len(handed), "asked": sum(look["why"] == "asked" for look in handed),
                  **{how: came["how"][how] for how in
                     ("reply", "open", "no_reply", "given_up", "overtaken", "at_work")}},
        "replies": {"all": len(replies), "in_a_chat": sum(reply.writer != "look"
                                                          for reply in replies),
                    **{fate: fates[fate] for fate in ("as_written", "changed", "sent_back",
                                                      "not_used", "overtaken", "waiting")}},
        "changed_by": _within([1 - reply.sent["share"] for reply in replies
                               if reply.fate() == "changed"], 5, 2),
        "sent_later": sum(reply.fate() == "sent_back" and reply.sent_later() for reply in replies),
        "no_reply": {"all": len(needless), "answered": sum(
                         number in answered for number, back in needless if not back),
                     "brought_back": sum(back for _, back in needless)},
        "loose": _loose([reply for reply in replies if reply.has_words]),
        "wrong": {"all": sum(reply.wrong for reply in replies),
                  "sent": sum(reply.wrong and reply.sent is not None for reply in replies)},
        "unread": _unread([reply for reply in replies if reply.sent and reply.has_words]),
        "seconds": _seconds(replies, _there(store, job, first, last)),
        "tokens": _tokens(store, job, first, last, len(handed), state),
    }


def _place(row: Any) -> tuple[str, str, str]:
    """Which message a row is about."""
    return row["source"], row["conversation"], row["message"]


def _within(values: Iterable[float], tenths: int, digits: int | None = None) -> float | None:
    """What so many tenths of the values do not exceed, or None where there are none."""
    values = sorted(values)
    return round(values[-(-len(values) * tenths // 10) - 1], digits) if values else None


# The messages

def _messages(its: Iterable[Any], answered: set[int], first: int, last: int, by: Clock) -> dict:
    """What `counted` says of the messages. Each is the first version of one, whose identifier is
    the moment at which it was sent."""
    came = [task for task in its if task["version"] == 1
            and first <= int(task["message"]) / 1000 < last]
    left: dict[str, list] = {why: [] for why in _LEFT_OUT}
    for task in came:
        why = _left_out(task)
        if why:
            left[why].append(task)
    return {"days": len({by.date(int(task["message"]) / 1000) for task in came}),
            "messages": {"all": len(came), "meant": len(came) - len(left["not_named"])},
            **{why: {"all": len(out), "answered": sum(task["id"] in answered for task in out)}
               for why, out in left.items()}}


def _left_out(task: Any) -> str | None:
    """The word of the rule that left a message out when it was filed, as far as it is known. One
    that its author deleted since has it in `was`. One that the person closed, or answered with a
    quote, has another word by now. It is known by the moment at which it was set aside, and
    whether it asks something is seen once more by its words."""
    words = f"{task['why']} {task['was']}".split()
    if task["aside_at"] == task["filed_at"] and not set(words) & set(_LEFT_OUT):
        message = {"text": task["text"], "quote": "", "mentions": ()}
        return addressing.meant(message, {"follow": "all"}, (), ()) or "not_named"
    return next((why for why in _LEFT_OUT if why in words), None)


def _answered(store: Any, job: str) -> set[tuple]:
    """The messages behind which the next one of their chat is the person's, and came within
    `ANSWER` seconds or quotes them. That is an answer as far as anybody can tell. One that quotes
    something else is none, and neither is what was deleted since, which stands between no other
    two."""
    rows = store._all(
        "SELECT source, conversation, id AS message, own, text, quote FROM messages WHERE job = ? "
        "AND waiting = 0 AND gone_at IS NULL ORDER BY source, conversation, id", (job,))
    return {_place(said) for said, then in itertools.pairwise(rows)
            if then["own"] and _place(said)[:2] == _place(then)[:2]
            and (addressing.stands(said["text"], then["quote"]) if then["quote"]
                 else int(then["message"]) - int(said["message"]) <= 1000 * ANSWER)}


# The looks

def _came_of(store: Any, job: str, handed: list, its: dict[int, Any], written: list) -> dict:
    """What came of these looks: in `how` the number of each outcome, and in `needless` the number
    of each task of which one of them said that it needs no reply, with whether the person brought
    it back."""
    since: dict[int, list] = {}
    for line in store._all("SELECT at, what, name FROM changes WHERE job = ? AND what IN "
                           "('task_closed', 'task_taken', 'task_waiting', 'task_asked')", (job,)):
        since.setdefault(int(line["name"]), []).append((line["at"], line["what"]))
    wrote = set()
    for reply in written:
        since.setdefault(reply.task["id"], []).append((reply.at, "draft"))
        wrote.add((reply.look, reply.task["id"]))
    how: collections.Counter = collections.Counter()
    needless = []
    for look in handed:
        if look["how"] != "stored":
            how[look["how"] or "at_work"] += 1
            continue
        said = {}
        for number in json.loads(look["tasks"]):
            then = min((one for one in since.get(number, ()) if one[0] >= look["ended"]),
                       default=(0, ""))[1]
            said[number] = ("reply" if (look["id"], number) in wrote else
                            _said(look, its[number], then))
        needless += [(number, what == "brought_back") for number, what in said.items()
                     if what in ("no_reply", "brought_back")]
        # The most that came of it names it: a reply, or else something that is open.
        how[next((what for what in ("reply", "open") if what in said.values()), "no_reply")] += 1
    return {"how": how, "needless": needless}


def _said(look: Any, task: Any, then: str) -> str:
    """What a look said of a task to which it wrote no reply: `no_reply` where it needs none,
    `brought_back` where the person opened such a one again, and `open` where something is missing
    or to be done. `then` is the first thing that somebody did with the task after the look: the
    word of a line of `jobos.server.changes`, `draft` for a reply, or "" for nothing.

    What needs no reply is set aside while the look goes on, and that moment stays with the task
    until it is on the list again. It is a later one where the message was taken for deleted for a
    while. What is missing or to be done has words, which stay with the task when the person
    settles it and opens it again."""
    if task["aside_at"] is not None and task["aside_at"] <= look["ended"]:
        return "no_reply"
    if not then:
        return "no_reply" if task["why"] == "no_reply" else "open"
    back = then in ("task_taken", "task_waiting") and task["kept"] and not task["said"]
    return "brought_back" if back else "open"


# The replies

class _Reply:
    """What one call stored for a task: a reply, or several of which the person sends one."""

    def __init__(self, drafts: list, task: Any):
        self.drafts, self.task = drafts, task
        self.next: _Reply | None = None         # the reply to the same task that came after it
        self.told: Any = None       # the look by whose message the person was told of it (`_told`)
        self.at, self.writer, self.look = (drafts[0][key] for key in
                                           ("created_at", "writer", "look"))
        # Whoever quotes the message and answers in words of their own has not used the reply.
        self.sent = next((draft for draft in drafts
                          if draft["state"] == "sent" and draft["how"] != "quoted"), None)
        self.has_words = drafts[0]["gone_at"] is None
        self.wrong = any(draft["wrong_at"] is not None for draft in drafts)

    def fate(self) -> str:
        """What became of it, as `counted` names it. A later reply to the same task came because the
        person wanted another one, also where nobody handed on what they had said."""
        if self.sent:
            return "changed" if self.sent["how"] == "words" else "as_written"
        if any(draft["back_at"] is not None for draft in self.drafts):
            return "sent_back"
        if any(draft["replaced_at"] is not None and self._was_overtaken(draft)
               for draft in self.drafts):
            return "overtaken"
        if self.next:
            return "sent_back"
        return "waiting" if self.drafts[0]["state"] == "ready" else "not_used"

    def _was_overtaken(self, draft: Any) -> bool:
        """Whether a draft stopped waiting at the moment at which its message was edited or deleted,
        or its words were taken out."""
        return draft["gone_at"] == draft["replaced_at"] or (
            self.task["why"] in ("replaced", "gone")
            and self.task["closed_at"] == draft["replaced_at"])

    def sent_later(self) -> bool:
        """Whether a later version of it was sent."""
        return self.next is not None and (self.next.sent is not None or self.next.sent_later())


def _loose(replies: list[_Reply]) -> dict | None:
    loose = [reply for reply in replies if any(draft["loose"] != "[]" for draft in reply.drafts)]
    return {"all": len(loose), "changed": sum(reply.fate() == "changed" for reply in loose),
            "of": len(replies)} if replies else None


def _told(store: Any, job: str, first: int, replies: list[_Reply]) -> None:
    """Note at each of these replies the look by whose message the person was told of it. One that
    was ready before the end of its look has a row of its own from the moment at which it was
    stored (`Looks.ahead`), and the message of the look says nothing of it."""
    rows = store._all("SELECT id, tasks, why, tries, ended, told, told_at FROM looks "
                      "WHERE job = ? AND ended >= ?", (job, first))
    by = {look["id"]: look for look in rows}
    ahead = {(task, look["ended"]): look for look in rows if not look["tries"]
             for task in json.loads(look["tasks"])}
    for reply in replies:
        look = ahead.get((reply.task["id"], reply.at), by.get(reply.look))
        reply.told = look if look is not None and look["told"] in _TOLD else None


def _unread(replies: list[_Reply]) -> dict | None:
    """How many of these replies, which were sent, nobody can have read before. The time to read one
    begins when the person was told of it, and when it was written where they were not told or had
    sent it before."""
    def unread(reply: _Reply) -> bool:
        sent, look = int(reply.sent["sent_message"]) / 1000, reply.told
        since = look["told_at"] if look and look["told_at"] <= sent else reply.at
        return sent - since < GLANCE + reply.sent["letters"] / LETTERS

    return {"all": sum(map(unread, replies)), "of": len(replies)} if replies else None


def _seconds(replies: list[_Reply], there: Callable[[float], bool]) -> dict | None:
    """How long it took from a message to the moment at which the person was told of the reply. One
    reply can answer several messages, and its task is that of the oldest. When a message was edited
    nobody knows, so the reply to a later version is none of these."""
    waits = [reply.told["told_at"] - looks._asked_at(reply.task) for reply in replies
             if reply.told and reply.told["why"] == "rule"
             and reply.task["version"] == 1 and there(looks._asked_at(reply.task))]
    return {"half": _within(waits, 5), "most": _within(waits, 9), "of": len(waits)} \
        if waits else None


def _there(store: Any, job: str, first: int, last: int) -> Callable[[float], bool]:
    """What tells whether the person was there at a moment, as the rule of the looks takes it: the
    screen of a computer of the job was recorded then, or a while before (`Numbers.there`)."""
    numbers = store.looks.numbers
    rows = store._all(
        "SELECT start, ended FROM segments WHERE job = ? AND track = ? AND start >= ? "
        "AND start < ? ORDER BY start",
        (job, ring.VIDEO, first - numbers.recent - numbers.there - ring.PERIOD, last))
    starts = [row["start"] for row in rows]
    ends = list(itertools.accumulate((ring.period_end(row["start"]) if row["ended"] is None
                                      else row["ended"] for row in rows), max))

    def there(moment: float) -> bool:
        at = bisect.bisect_right(starts, moment)
        return at > 0 and moment - ends[at - 1] <= numbers.there

    return there


# The models

def _tokens(store: Any, job: str, first: int, last: int, number: int,
            state: Path | None) -> dict | None:
    """What so many looks took. New input is what the provider had not in its cache, with what it
    put there, as `jobos.server.usage` sums it. The server takes a request in up to an hour after
    it ended. One that still waits is counted where it lies, and once where it is in both places."""
    # The files first: a line that the server takes in meanwhile is in the table by then.
    waits = [row for row in store.usage.not_taken(state) if row["job"] == job
             and row["what"] == "replies" and first <= row["at"] < last]
    asked = {row["id"]: row for row in (*waits, *store._all(
        "SELECT * FROM usage WHERE job = ? AND what = 'replies' AND at >= ? AND at < ?",
        (job, first, last)))}.values()
    if not asked or not number:
        return None
    new = sum((row["new"] or 0) + (row["written"] or 0) for row in asked)
    output = sum(row["output"] or 0 for row in asked)
    return {"a_look": round((new + output) / number), "new": new, "output": output,
            "at_least": any(row["ended"] == "answered" and
                            None in (row["new"], row["written"], row["output"]) for row in asked)}
