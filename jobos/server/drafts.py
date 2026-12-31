"""What an agent stores of a task: a reply that the person can send, held to what it rests on.

A person asks their agent for a reply to a message, and the agent stores one result for the task of
that message (`settle`): the reply itself, what has to be known for one, that none is needed, or
what is to be done. The person reads it, changes it and sends it. Nothing here sends anything.

A wrong reply that is sent is worse than none, and no program can tell whether one is right. What
one can tell is held here, in this order:

1. each task is one that this writer may settle, and it is open. In a chat one that is closed can be
   opened again, unless its message was edited since: the newer version has a task of its own;
2. nobody wrote in the conversation since the writer was given it, and no message of it was edited
   or deleted (`seen`);
3. each quote stands where it is said to stand (`jobos.server.rests`);
4. the texts are no longer than they may be (`MOST`);
5. no text that the writer wrote holds what looks like a password or a key;
6. the day by which something is to be done is one that can be meant.

The first check that fails refuses the result, and a result that is refused leaves nothing behind.
The quotes are looked for before the transaction that writes, because that takes a while and every
delivery of a reader waits for the records meanwhile. So the first three are held again within it: a
message that was filed in between refuses the reply like any other, and so does a deletion of
something that it rests on (`jobos.server.forgetting`).

Who writes says what may be stored (`WRITERS`). In a chat the person is there, and the agent stores
whatever they say. The daily pass looks through what was set aside by a guess and says of each
whether the guess was right. A run that nobody watches stores nothing.

The replies that one call stores are one *round*. There are several only where the answer is the
person's to choose, each with a label. What a round rests on is kept beside it, in the words of the
place itself. What was said of a task without a reply, as what is missing for one, rests on round 0.
A deletion finds by these rows which words of an agent go with a recording, a note or a statement.
So whatever is written of a task is written with what it rests on, and that stays as long as one of
the texts does.
"""

from __future__ import annotations

import hashlib
import json
import re
import unicodedata
from datetime import date, timedelta
from pathlib import Path
from typing import Any, Callable, Collection

from jobos.server import addressing, changes, chores, forgetting, promises, rests, taking, tasks
from jobos.server.clock import Clock
from jobos.server.refused import Refused

MOST = {"text": 1500, "what": 120, "why": 120, "missing": 300, "to_do": 200, "label": 40}
"""How many characters each text of a result may have. `text` is a reply, `missing` what has to be
known for one, and `why` the reason for which none is needed."""

CHOICES, RESTS = 3, 8
"""How many replies one result may have to choose from, and how many things it may rest on."""

QUOTED = 200
"""How many characters of a passage an agent in a chat is given with a reply that is there. All of
it is with the task."""

NAME = 80
"""How many characters the name of somebody may have for whom the person waits."""

TASKS = 50
"""How many tasks one result may be for."""

OUTCOMES = ("reply", "missing", "nothing", "to_do", "waiting", "taken", "done", "open")
"""What can come of a task: a reply is ready; something is not known that a reply hangs on; none is
needed; there is something to do and nothing to write yet; the person waits for somebody; the agent
works on it with them; it is done; it is the person's again."""

WRITERS = {
    "look": ("reply", "missing", "nothing", "to_do"),
    "pass": ("done", "to_do", "open"),
    "chat": OUTCOMES,
    "mcp": OUTCOMES,
    "package": ("reply", "missing", "done"),
    "autopilot": ("reply",),
    "unattended": (),
}
"""Who can write, each with what it may store: a run that looks at one conversation, the daily pass,
an agent in a chat with the person, one that asks over MCP, a pass of another maker, the agent that
works a task (`jobos.server.autopilot`), and any other run, which nobody watches."""

WITH_THEM = ("chat", "mcp")
"""Who writes while the person is there. What they say of a reply (`word`) is taken from these
alone: any other run reads what others wrote, and could take that for the person's own word."""

IN_A_CHAT = (*WITH_THEM, "autopilot")
"""Whose reply is no look's, so that a row is made by which the person is told of it."""

GUESSES = ("own_words", "short")
"""Why a task was set aside where the daily pass says whether that was right."""

WINDOW = 200
"""How many messages of a conversation `seen` stands for, the newest of them. A reader sees no edit
of one that is further back."""

_KEYS = ("tasks", "outcome", "what", "text", "choices", "rests_on", "to_do", "by", "waits_for",
         "same_as", "word", "writer", "look", "seen")

_JOINED = ("reply", "missing", "to_do")
"""The outcomes that several tasks share: one reply answers them, or would."""

_RESTING = (*_JOINED, "nothing")
"""The outcomes with a text that can rest on something."""

_OF_A_REPLY = ("reply", "missing", "nothing")
"""The outcomes that speak of a reply. What the person promised is no message and gets none."""

_WORDS = ("what", "text", "to_do", "by", "waits_for")
_STORES = {"to_do": ("what", "to_do", "by", "waits_for"), "nothing": ("text",),
           "waiting": ("waits_for",), "done": (), "taken": (), "open": ()}
"""Which of these words each outcome stores. A reply and what is missing store them all."""

_TEXTS = ("what", "missing", "to_do", "note")
"""The columns of a task that hold words of an agent."""

_TURNS = ("LRE", "RLE", "LRO", "RLO", "PDF", "LRI", "RLI", "FSI", "PDI")
"""The signs that turn the direction of the text behind them, by `unicodedata.bidirectional`. With
one of them a field of the page can show digits in another order than a copy of it has them. The
marks LRM, RLM and ALM are none of them: people who write from right to left type those."""

_SEEN = re.compile(r"([1-9][0-9]{12})(?:\.([0-9a-f]{12}))?")
_NO_SEEN = "A reply names in `seen` the newest message that its writer was given"
_DAY = re.compile(r"[0-9]{4}-[0-9]{2}-[0-9]{2}")

_CLOSED = {
    "sent": "the person has answered",
    "answered": "the person has answered",
    "dismissed": "the person said that it needs no reply",
    "done": "it is done",
    "replaced": "its message was edited",
    "gone": "its message was deleted",
    "no_reply": "it needs no reply",
    "own_words": "the person has written there since",
    "not_named": "its message is for others",
    "short": "its message asks nothing",
    promises.NO_PROMISE: "it is no promise of the person any more",
}
"""Why a task is closed, in the words of a refusal."""

_WENT_ON = "The conversation went on meanwhile. What came since stands under `said`."
_ASKED = ("The conversation went on meanwhile. What came since stands under `said` and, where it "
          "is for the person, under `tasks`: this look settles that as well.")
_CHANGED = ("The conversation is not as it was: a message of it was edited, deleted or read only "
            "now. `tasks` and `said` have it as it is.")

_SOURCE = ("kind", "client", "at", "until", "side", "note", "statement", "message", "quote",
           "title", "earliest")
"""The columns of `draft_sources` that say what one thing is on which a reply rests."""


class _WentOn(Exception):
    """The conversation is another than the writer was given. `changed` says that a message of it
    was edited or deleted, and `since` is the newest one that the writer had."""

    def __init__(self, task: dict, since: str, changed: bool):
        super().__init__()
        self.task, self.since, self.changed = task, since, changed


# What a request holds. A key whose value is None counts as one that is left out.

def _bad(sentence: str) -> Refused:
    return Refused(400, "bad_request", f"{sentence}.")


def _text(given: dict, key: str, what: str = "") -> str | None:
    """A text of the request without the blanks at its ends and without the signs that turn its
    direction, or None where it has none."""
    value = given.get(key)
    if value is None:
        return None
    if not isinstance(value, str):
        raise _bad(f"{what or f'`{key}`'} is a text")
    return "".join(sign for sign in tasks.storable(value)
                   if unicodedata.bidirectional(sign) not in _TURNS).strip()


def _line(given: dict, key: str, what: str = "") -> str | None:
    """A text that is shown on one line. A break in it is a blank."""
    value = _text(given, key, what)
    return None if value is None else " ".join(value.split())


def _several(given: dict, key: str, what: str, least: int, most: int) -> list[dict]:
    """A list of objects."""
    value = given.get(key)
    if not isinstance(value, list) or not all(isinstance(one, dict) for one in value):
        raise _bad(f"`{key}` is a list of {what}, each an object")
    if not least <= len(value) <= most:
        raise _bad(f"`{key}` has {len(value)} {what} and may have {least} to {most}")
    return value


def _request(body: dict) -> dict:
    """What `settle` is asked to store, held to every rule that needs no look at the records and
    is none of the six checks."""
    more = taking.SAID if body.get("writer") == "look" else ()
    others = sorted(set(body) - {*_KEYS, *more})
    if others:
        raise _bad(f"A result takes {', '.join(_KEYS)} and not: {', '.join(others)}")
    given = {key: value for key, value in body.items() if value is not None}
    writer, outcome = given.get("writer"), given.get("outcome")
    if not isinstance(writer, str) or writer not in WRITERS:
        raise _bad(f"`writer` is one of {', '.join(WRITERS)}")
    if not WRITERS[writer]:
        raise Refused(403, "unattended",
                      "JobOS takes a reply from a chat with the person and from its own runs. This "
                      "run is none of these, or Hermes did not say what it is, so nothing was "
                      "stored.")
    if outcome not in OUTCOMES:
        raise _bad(f"`outcome` is one of {', '.join(OUTCOMES)}")
    if outcome not in WRITERS[writer]:
        raise Refused(403, "not_here",
                      f"`{outcome}` is not stored from here. This run may store "
                      f"{', '.join(f'`{one}`' for one in WRITERS[writer])}.")
    if (writer == "look") != ("look" in given) or type(given.get("look", 0)) is not int:
        raise _bad("`look` is the number of the look that writes, and nobody else has one")
    numbers = given.get("tasks")
    if not isinstance(numbers, list) or not 1 <= len(numbers) <= TASKS \
            or not all(type(one) is int for one in numbers):
        raise _bad(f"`tasks` is a list of 1 to {TASKS} numbers of tasks")
    same = given.get("same_as")
    if same is not None and (type(same) is not int or same in numbers or outcome not in _JOINED):
        raise _bad("`same_as` is the number of another task, and goes with a reply, with what is "
                   "missing or with what is to be done")
    asked = {"writer": writer, "outcome": outcome, "tasks": list(dict.fromkeys(numbers)),
             "same_as": same, "look": given.get("look"),
             "what": _line(given, "what"), "to_do": _line(given, "to_do"),
             "by": _text(given, "by"), "say": "", "replies": [],
             "word": _text(given, "word") if writer in WITH_THEM else None,
             "whom": _text(given, "waits_for") or "", "rests_on": [], "seen": None, "read": None,
             "rated": {key: given[key] for key in more if key in given}}
    if asked["whom"]:
        asked["whom"] = _whom(asked["whom"], "`waits_for`")
    if "rests_on" in given:
        things = _several(given, "rests_on", "things", 0, RESTS)
        asked["rests_on"] = things if outcome in _RESTING else []
    # Without this an agent would tell the person of a day that nobody has written down.
    lost = [key for key in _WORDS if given.get(key) and key not in _STORES.get(outcome, _WORDS)]
    if lost:
        raise _bad(f"`{outcome}` stores no {' and no '.join(f'`{key}`' for key in lost)}. Leave "
                   "it out, and tell the person that it is not kept with the task")
    if "choices" in given and (outcome != "reply" or "text" in given):
        raise _bad("`choices` stand in the place of the `text` of a reply")
    if outcome == "reply":
        asked["replies"] = _replies(given)
        read = given.get("seen")
        # What a look was given the records know themselves (`_held_to_look`).
        if writer != "look" and read is not None and (
                not isinstance(read, str) or not _SEEN.fullmatch(read)):
            raise _bad(_NO_SEEN)
        asked["seen"] = asked["read"] = read
    elif outcome in ("missing", "nothing"):
        asked["say"] = _line(given, "text") or ""
    for needs, key, says in (("missing", "say", "`text` says what has to be known for a reply"),
                             ("to_do", "to_do", "`to_do` says what is to be done"),
                             ("waiting", "whom", "`waits_for` says whose answer the person waits "
                                                 "for")):
        if outcome == needs and not asked[key]:
            raise _bad(f"{says}, and this has none")
    return asked


def _replies(given: dict) -> list[tuple[str, str]]:
    """The replies of a request, each with its label. One that is no choice has none."""
    if "choices" not in given:
        replies = [("", _text(given, "text") or "")]
    else:
        replies = [(_line(one, "label", "The label of a choice") or "",
                    _text(one, "text", "A choice") or "")
                   for one in _several(given, "choices", "replies", 2, CHOICES)]
        labels = [label.casefold() for label, _ in replies]
        if "" in labels or len(set(labels)) < len(labels):
            raise _bad("Each of the `choices` has a `label` of its own")
        if len({" ".join(text.split()) for _, text in replies}) < len(replies):
            raise _bad("Two of the `choices` are the same reply")
    if not all(text for _, text in replies):
        raise _bad(f"A reply has 1 to {MOST['text']:,} characters, and this has none")
    return replies


def _whom(given: Any, what: str) -> str:
    """The name of somebody for whom the person waits, or the refusal of what is none."""
    name = given.strip() if isinstance(given, str) else ""
    if not 1 <= len(name) <= NAME or any(       # half of a pair of signs is `Cs`
            unicodedata.category(sign) in ("Cc", "Cs", "Zl", "Zp") for sign in name):
        raise _bad(f"{what} is the name of somebody, on one line of 1 to {NAME} characters")
    return name


# The conversation as a writer was given it.

def seen(db, task) -> str | None:
    """What the conversation of a task is at this moment, as whoever writes a reply sends it back:
    the id of its newest message, and signs that stand for its newest `WINDOW` messages as they
    are. By the id alone nobody could tell that one of them was edited or deleted since. A promise
    has no conversation, and None here."""
    newest = db.execute("SELECT MAX(id) FROM messages WHERE job = ? AND source = ? "
                        "AND conversation = ? AND waiting = 0", _place(task)).fetchone()[0]
    return None if newest is None else f"{newest}.{_as_they_are(db, task, newest)}"


def _place(task) -> tuple[str, str, str]:
    return task["job"], task["source"], task["conversation"]


def _as_they_are(db, task, newest: str) -> str:
    rows = db.execute("SELECT id, digest, gone_at IS NOT NULL FROM messages WHERE job = ? "
                      "AND source = ? AND conversation = ? AND waiting = 0 AND id <= ? "
                      "ORDER BY id DESC LIMIT ?", (*_place(task), newest, WINDOW))
    return hashlib.sha256(json.dumps([tuple(row) for row in rows]).encode()).hexdigest()[:12]


def _found(store, job: str, number: int | str):
    """The task of that number, as `Tasks` reads it, or the refusal of a number that is none. An
    address can have anything in the place of its number, so the sentence does not repeat that."""
    try:
        return store.tasks._found(job, number)
    except tasks.TasksError:
        which = f"task {number}" if isinstance(number, int) else "task of that number"
        raise Refused(404, "no_task", f"This job has no {which}.") from None


def _hold(store, db, job: str, asked: dict) -> list:
    """The tasks of a request as they stand now, the one whose message is the oldest first, and
    behind them the one that is the same thing: the first two checks. A message leads what was
    promised, wherever the request names it, and what speaks of a reply is for messages alone. The
    work on a promise is the work on the message that it is part of, whose reply the agent was
    given."""
    found = [_found(store, job, number) for number in asked["tasks"]]
    if asked["outcome"] == "taken":
        found = [_found(store, job, number) for number in dict.fromkeys(
            task["part_of"] or task["id"] if promises.is_one(task) else task["id"]
            for task in found)]
    found.sort(key=promises.order)
    if asked["outcome"] in _OF_A_REPLY and (no := next(filter(None, map(chores.no_reply, found)),
                                                       "")):
        raise Refused(409, "not_allowed", no)
    if len({_place(task) for task in found}) > 1:
        if asked["outcome"] in _JOINED:
            raise _bad("One result is for tasks of one chat, and these are of several")
        if any(thing.get("from") == "chat" for thing in asked["rests_on"]):
            raise _bad("What rests on a chat is for tasks of that chat, and these are of several")
    if asked["same_as"] is not None:
        found.append(_found(store, job, asked["same_as"]))
        if promises.is_one(found[0]):
            found.sort(key=promises.order)
    if asked["look"] is not None:
        _held_to_look(store, db, job, asked, found)
    by_pass = asked["writer"] == "pass"
    for task in found:
        if task["state"] == "closed" and (by_pass or asked["outcome"] != "open"
                                          or _newer(db, task) is not None):
            raise Refused(409, "closed", _closed(db, task))
        if by_pass and (task["state"] != "aside" or task["why"] not in GUESSES):
            raise Refused(409, "not_yours", f"Task {task['id']} is none of those that were set "
                                            "aside as answered or as too short.")
    if asked["outcome"] == "reply" and asked["read"] is None:
        raise _bad(_NO_SEEN)
    if asked["seen"] is not None:
        since, was = _SEEN.fullmatch(asked["seen"]).groups()
        changed = was is not None and was != _as_they_are(db, found[0], since)
        if changed or db.execute("SELECT 1 FROM messages WHERE job = ? AND source = ? "
                                 "AND conversation = ? AND waiting = 0 AND id > ?",
                                 (*_place(found[0]), since)).fetchone() is not None:
            raise _WentOn(found[0], since, changed)
    return found


def _newer(db, task) -> int | None:
    """The number of the task that has the words which the message of this one has now. None where
    this is its newest version."""
    return db.execute("SELECT MAX(id) FROM tasks WHERE job = ? AND source = ? AND conversation = ? "
                      "AND message = ? AND version > ?",
                      (*_place(task), task["message"], task["version"])).fetchone()[0]


def _held_to_look(store, db, job: str, asked: dict, found: list) -> None:
    """Hold a result of a look to what the look is for, before the checks that hold for everybody.

    Each task is one that the look still has to settle, and not one that the person has seen to
    meanwhile. What is the same thing (`same_as`) is open with somebody who asks in this look, as
    `rests.given` names it there: the messages of one person could otherwise have what somebody else
    asked taken off the list. A promise is open with anybody, unless it is part of another task, and
    no look takes one off the list (`Tasks.put`).

    What the look was given is held against the conversation for every outcome, once: a group that
    never rests would get no reply otherwise. The second time it is taken as it is, and a reply says
    up to which message it was written."""
    look = store.looks.of(job, asked["look"])
    left = store.looks.left(look)
    its = [task for task in found if task["id"] != asked["same_as"]]
    for task in its:
        if task["state"] in ("aside", "closed"):
            raise Refused(409, "closed", _closed(db, task))
        if task["id"] not in left:
            raise Refused(409, "not_yours",
                          f"Task {task['id']} is none of those that this look still has to settle.")
    for other in found[len(its):]:
        if promises.is_one(other):
            theirs = other["part_of"] in (None, *(task["id"] for task in its))
        else:
            theirs = any(addressing.alike(task["author"], name) for task in its
                         for name in (other["author"], other["whom"]))
        if other["state"] in ("aside", "closed") or not theirs:
            raise Refused(409, "not_yours", f"Task {other['id']} is not open with anybody who asks "
                                            "something in this look.")
    if not look["seen"]:
        raise _bad("This look was not given its conversation yet")
    asked["read"] = look["seen"]
    asked["seen"] = None if look["went_on"] else look["seen"]


def _closed(db, task) -> str:
    """The sentence on a task that is closed. Where its message was edited, it names the task that
    has the new words."""
    said, newer = f"Task {task['id']} is closed by now: {_CLOSED[task['why']]}", _newer(db, task)
    if newer is not None:
        said += ", and" if task["why"] == "replaced" else ". Its message was edited since, and"
        said += f" task {newer} has the new words"
    return f"{said}."


def _went_on(store, root: Path, job: str, asked: dict, by: Clock, was: _WentOn) -> Refused:
    """The refusal of a reply to a conversation that went on. It has what came since, and a new
    `seen` for the next one. That is taken before the words are, so that a message which comes
    between the two refuses the next reply as well.

    To a look belongs from then on what was asked there meanwhile. It is told the number of each of
    these messages, under `tasks`."""
    with store.transaction() as db:
        now, tasks = seen(db, was.task), asked["tasks"]
        if asked["look"] is not None:
            tasks = store.looks.goes_on(db, job, asked["look"], now)
    given = rests.given(store, root, job, tasks, by)
    if was.changed:
        return Refused(409, "went_on", _CHANGED, tasks=given["tasks"], said=given["said"], seen=now)
    said, new = ([one for one in given[key] if one["id"] > was.since] for key in ("said", "tasks"))
    if new:
        return Refused(409, "went_on", _ASKED, tasks=new, said=said, seen=now)
    return Refused(409, "went_on", _WENT_ON, said=said, seen=now)


# The checks of what is to be stored.

def _measured(asked: dict) -> None:
    """The fourth check: no text is longer than it may be."""
    texts = [("The reply", "text", text) for _, text in asked["replies"]]
    texts += [("The label of a choice", "label", label) for label, _ in asked["replies"]]
    texts += [("What is missing", "missing", asked["say"])] if asked["outcome"] == "missing" else []
    texts += [("The reason", "why", asked["say"])] if asked["outcome"] == "nothing" else []
    texts += [("`what`", "what", asked["what"] or ""), ("`to_do`", "to_do", asked["to_do"] or ""),
              ("`word`", "text", asked["word"] or "")]
    for name, limit, text in texts:
        _short_enough(name, limit, text)


def _short_enough(name: str, limit: str, text: str) -> None:
    if len(text) > MOST[limit]:
        raise Refused(400, "too_long", f"{name} has {len(text):,} characters and may have "
                                       f"{MOST[limit]:,}.")


def _written(asked: dict) -> list[str]:
    """Every text of a result in the words of its writer. The quotes are none of them: they are
    looked up, and what is secret is left out of them there."""
    return [text for text in (
        *(text for one in asked["replies"] for text in one),
        *(asked[key] for key in ("say", "what", "to_do", "whom", "word"))) if text]


def _day(text: str | None, today: date) -> str | None:
    """The sixth check: the day by which something is to be done is one from yesterday, which it
    can still be for the person, to a year ahead."""
    if not text:
        return None
    try:
        day = date.fromisoformat(text) if _DAY.fullmatch(text) else None
    except ValueError:
        day = None
    if day is None:
        says = "no day"
    elif day < today - timedelta(days=1):
        says = f"{day}, which is over"
    elif day > today + timedelta(days=366):
        says = f"{day}, which is more than a year ahead"
    else:
        return text
    raise Refused(400, "bad_day", f"`by` is {says}. A day is written YYYY-MM-DD.")


def _told(store, job: str, task: int, rows: list[dict]) -> list[str]:
    """The texts in one of which each word of a reply has to stand that is not to be named as one
    that stands nowhere: what it rests on, the conversation, what the person said of earlier
    replies, and what they told JobOS of themselves and of the job."""
    whole, settings = store.tasks.task(job, task), store.job_settings.all(job)
    place = whole["source"], whole["conversation"]
    said = [*whole["earlier"], *filter(None, [whole["asked"]]), *whole["later"]]
    brief = store.notes.brief(job)
    return [text for text in (
        *(row["quote"] for row in rows), *(_called(store, job, row) for row in rows),
        *(one[key] for one in said for key in ("author", "text", "quote")),
        *(name for one in said for name in one["files"]), whole["title"], store.job(job)["name"],
        *(one["back"]["word"] for one in whole["drafts"] if one["back"]),
        *(one["word"] for one in rests.said_of_replies(store, job, place)),
        *(settings[key] for key in ("description", "person")), *settings["others"],
        *((brief["title"], brief["text"]) if brief else ())) if text]


def _called(store, job: str, row: dict) -> str | None:
    """What a thing is called on which a reply rests: the title of a window or of a note, and of a
    statement its sentence. None for the others, and for one that went since it was looked up, for
    which the write refuses the reply."""
    for kind, name in (("note", "title"), ("statement", "text")):
        if row["kind"] == kind:
            found = store._one(f"SELECT {name} FROM {kind}s WHERE job = ? AND id = ?",
                               (job, row[kind]))
            return found and found[0]
    return row["title"]


# Storing.

def settle(store, root: Path, job: str, body: dict, by: Clock, now: float,
           within: Callable[[Any], None] | None = None) -> dict:
    """Store what came of one task, or of several that one reply answers.

    `body` has

    - `tasks`, their numbers, and `outcome`, one of `OUTCOMES`;
    - `writer`, one of `WRITERS`, and for a look its number under `look`;
    - `text`: for `reply` the words, for `missing` what has to be known, where it was looked for and
      who could know it, and for `nothing` why none is needed, which can be left out. Two or three
      `choices`, each with a `label` and a `text`, stand in the place of the text of a reply;
    - `what` is asked, on one line;
    - `rests_on`, what the reply rests on, or what is missing or to be done, or the reason, each as
      `rests.look_up` reads it. What rests on a chat is for tasks of that chat alone;
    - `to_do`, what is left for the person to do, also beside a reply, and `by` which day. What a
      result does not name of the two stays as it is. An empty text takes it away, and an empty
      `to_do` its day as well;
    - `waits_for`, whose answer the person waits for once a reply that asks is sent;
    - `same_as`, the number of another open task, of whatever chat, or of a promise, that is the
      same thing. It becomes a part of the first of `tasks`, but a message is never part of a
      promise. Where a look names a task that the agent of the autopilot has, `tasks` become a part
      of that one (`_with_agent`);
    - `word`, what the person said of the reply that was there. It is kept with that one, unless
      they sent it or its words were taken out;
    - `seen`, which `for_chat` gave, or the id of the newest message that the writer had read. A
      reply has to have it. With the id alone only what was written since is noticed;
    - from a look also what `taking.SAID` names: whether an agent could do it without the person,
      and how urgent and how large it is. It counts for the first of `tasks` and while the autopilot
      is on, and nothing is refused for it (`Taking.judged`).

    Returns `stored`, the numbers of the tasks, the one that leads first, `left`, the numbers of
    those that a look still has to settle, `comes`, how a reply that was written in a chat comes to
    the person: `message`, from JobOS in their messenger, `page`, on the page of JobOS, and None
    where there is none, and `to_send`, as `_to_send` gives it where an agent has `taken` a task.

    `within` is called with the connection once the result is written, in the same transaction: what
    it writes is there with the result or not at all.

    `root` is the server's data directory, `by` the clock of the job and `now` the moment. Refused
    are, with nothing stored: 400 `bad_request`; 403 `unattended`; 403 `not_here`, for an outcome
    that this writer may not store; 404 `no_look`; 404 `no_task`; and what the six checks find: 409
    `not_yours` and 409 `closed`; 409 `went_on`, with `said`, what came since, or with `tasks` and
    `said` as they are now where a message was edited or deleted, and with the new `seen`; 400
    `not_there`; 400 `too_long`; 400 `secret`; 400 `bad_day`.
    """
    asked = _request(body)
    here = asked["outcome"] == "reply" and asked["writer"] in IN_A_CHAT
    try:
        with store.transaction() as db:
            first = _hold(store, db, job, asked)[0]
            newest = forgetting.newest(db, job)
        rows = rests.look_up(store, root, job, tasks._task(first), asked["rests_on"], by) \
            if asked["rests_on"] else []
        _measured(asked)
        known = rests.secrets(store, job)
        if any(rests.holds_a_secret(text, known) for text in _written(asked)):
            raise Refused(400, "secret", "The result holds what looks like a password or a key.")
        day = _day(asked["by"], by.date(now))
        texts = [*_told(store, job, first["id"], rows), asked["word"] or ""] \
            if asked["replies"] else []
        # The message about the reply shows when each of these was, so the reply can name it.
        moments = [by.at(row["at"]) for row in rows if row["at"] is not None]
        loose = [rests.loose(text, texts, moments, by.date(now).year)
                 for _, text in asked["replies"]]
        with store.transaction() as db:
            found = _hold(store, db, job, asked)
            _still_there(db, job, rows, newest)
            with store.looks.storing(db, job, asked["look"], now) as left:
                awaits = _store(store, db, asked, found, rows, loose, day, now)
                if asked["look"] is not None:
                    store.taking.judged(db, job, found[0]["id"], asked["rated"], now)
                if within is not None:
                    within(db)
            if here:
                store.looks.in_a_chat(db, found[0], asked["tasks"], now)
            elif left and awaits:
                store.looks.ahead(db, asked["look"], found[0], asked["tasks"], now)
            # Read here, so that no reply is among them that is stored after this one was taken.
            to_send = _to_send(store, job, found) if asked["outcome"] == "taken" else None
    except (_WentOn, Refused) as no:
        refused = no if isinstance(no, Refused) else _went_on(store, root, job, asked, by, no)
        store.looks.refused(job, asked["look"], refused.code)
        raise refused from None
    return {"stored": [task["id"] for task in found if task["id"] != asked["same_as"]],
            "left": left, "comes": store.looks.way(job, now) if here else None,
            "to_send": to_send}


def _still_there(db, job: str, rows: list[dict], since: int) -> None:
    """Refuse what rests on something that was deleted after it was looked up. `since` is what
    `forgetting.newest` gave before that."""
    gone = forgetting.gone(db, job, rows, since)
    if gone is not None:
        raise Refused(400, "not_there", f"The {rests._ORDER[gone - 1]} thing that it rests on is "
                                        "not there any more: it was deleted meanwhile.",
                      number=gone)


def _to_send(store, job: str, found: list) -> list[dict] | None:
    """The replies that the person has still to send in tasks that an agent has just taken, each
    with its `task`, its `label` and its `text`, without what is secret. None where there is
    none."""
    return [{"task": task["id"], "label": one["label"], "text": one["text"]} for task in found
            for one in rests.replies(store, job, store.tasks.task(job, task["id"])["drafts"])
            if one["state"] == "ready"] or None


def _store(store, db, asked: dict, found: list, rows: list[dict], loose: list[list[str]],
           day: str | None, now: float) -> bool:
    """Write a result that was held to every check, within the transaction that holds the first two
    again. -> whether a reply awaits the person with it."""
    kept, outcome, first = store.tasks, asked["outcome"], found[0]
    if asked["word"]:
        _sent_back(db, first["id"], asked["word"], now)
    if outcome not in _JOINED:
        for task in found:
            _end(store, db, task, asked, rows, now)
        return False
    leads = _with_agent(store, first["job"], asked)
    its = [task["id"] for task in found if leads is None or task["id"] != asked["same_as"]]
    kept.join(db, first["id"], its[1:], now)
    # Another result takes the place of a reply that was lost with what it rested on.
    said = {"missing": asked["say"], "whom": asked["whom"], "lost_at": None}
    # A promise is told by the words of its statement, which the person can correct.
    if asked["what"] and not promises.is_one(first):
        said["what"] = asked["what"]
    if asked["to_do"] is not None:
        said["to_do"] = asked["to_do"]
    if asked["by"] is not None or asked["to_do"] == "":
        said["deadline"] = day
    number = 0
    if outcome == "reply" and leads is None:
        number = _drafted(db, first, asked, loose, now)
    judged = asked["look"] is not None and store.autopilot.is_on(first["job"])
    _rest(db, first, number, rows, (*said, "reason") if judged else said)
    if leads is None:
        kept.put(db, first["id"], "ready" if number else "yours", now, **said)
        return number > 0
    how = "which your agent has" if leads["state"] == "working" else \
        "about which your agent asks you"
    store.autopilot.say(first["job"], now, "joined", first["id"],
                        f"it asks for the same as task {leads['id']}, {how}", db=db)
    kept.under(db, first["id"], leads, now, **said)
    return False


def _with_agent(store, job: str, asked: dict) -> dict | None:
    """The task with which the messages of a look go, because they ask for the same (`same_as`) and
    the agent of the autopilot has it or asks the person something about it. None for everything
    else.

    That task leads, and it stays as it is: what comes of it is for all of them. Otherwise the
    newest message leads, and each time that somebody asks once more the turn would be stopped, or
    its question gone. A promise is led by the message all the same, because that has the chat. And
    what an agent stores in a chat with the person is their own word."""
    if asked["look"] is None or asked["same_as"] is None:
        return None
    other = _found(store, job, asked["same_as"])
    leads = _found(store, job, other["part_of"] or other["id"])
    return leads if store.autopilot.has(leads["id"]) and not promises.is_one(leads) else None


def _sent_back(db, task: int, word: str, now: float) -> bool:
    """Keep what the person said of the reply to a task that was written last. -> whether there is
    one that they have not sent. One whose words were taken out is none: what they said of it could
    say again what went with them."""
    return db.execute("UPDATE drafts SET back = ?, back_at = ? WHERE task = ? AND state != 'sent' "
                      "AND gone_at IS NULL "
                      "AND round = (SELECT MAX(round) FROM drafts WHERE task = ?)",
                      (word, now, task, task)).rowcount > 0


def _rest(db, task, round: int, rows: list[dict], said: Collection[str]) -> None:
    """Keep what a round rests on. `said` are the columns of the task that this result writes, with
    `reason` where a look says anew whether an agent could do it. What round 0 rested on before
    goes where none of its texts is left. Where an agent said something else of the task that stays
    (`forgetting.WORKED`), it becomes round -1: it is not shown with this result, and a deletion of
    it still finds those words."""
    if not any(task[name] for name in _TEXTS if name not in said):
        words = forgetting.PLACED if "reason" in said else forgetting.WORKED
        if db.execute(f"SELECT 1 FROM tasks t WHERE id = ? AND ({words})",
                      (task["id"],)).fetchone():
            [there] = db.execute("SELECT COALESCE(MAX(number), 0) FROM draft_sources "
                                 "WHERE task = ? AND round = -1", (task["id"],)).fetchone()
            db.execute("UPDATE draft_sources SET round = -1, number = number + ? "
                       "WHERE task = ? AND round = 0", (there, task["id"]))
        db.execute("DELETE FROM draft_sources WHERE task = ? AND round = 0", (task["id"],))
    [there] = db.execute("SELECT COALESCE(MAX(number), 0) FROM draft_sources WHERE task = ? "
                         "AND round = ?", (task["id"], round)).fetchone()
    for number, row in enumerate(rows, there + 1):
        # Only of a window nobody can tell the title later. That of a note is asked for by its id,
        # so that none is kept of a note that was removed.
        row = {**row, "title": row["title"] if row["kind"] == "screen" else None}
        db.execute(f"INSERT INTO draft_sources (task, round, number, job, {', '.join(_SOURCE)}) "
                   f"VALUES (?, ?, ?, ?, {', '.join('?' * len(_SOURCE))})",
                   (task["id"], round, number, task["job"], *(row[name] for name in _SOURCE)))


def _drafted(db, task, asked: dict, loose: list[list[str]], now: float) -> int:
    """Store the replies of one call. -> the number of their round."""
    [number] = db.execute("SELECT COALESCE(MAX(round), 0) + 1 FROM drafts WHERE task = ?",
                          (task["id"],)).fetchone()
    for (label, text), words in zip(asked["replies"], loose):
        db.execute("INSERT INTO drafts (job, source, task, conversation, text, state, created_at, "
                   "round, label, writer, look, loose, read) "
                   "VALUES (?, ?, ?, ?, ?, 'ready', ?, ?, ?, ?, ?, ?, ?)",
                   (task["job"], task["source"], task["id"], task["conversation"], text, now,
                    number, label, asked["writer"], asked["look"],
                    json.dumps(words, ensure_ascii=False), asked["read"].partition(".")[0]))
    return number


def _end(store, db, task, asked: dict, rows: list[dict], now: float) -> None:
    """Bring one task where an outcome without a reply sends it. What the person could have done
    themselves leaves the line in the record of changes that it leaves then."""
    kept, outcome, program = store.tasks, asked["outcome"], "program"
    if outcome == "open":
        kept.take(db, task, now, program, keep=asked["writer"] != "pass")
    elif outcome == "waiting":
        kept.wait(db, task, asked["whom"], now, program)
    elif outcome == "taken":
        # The reply that awaits them says that it will be done. So it stays the next step, unless
        # they have just said something against it.
        if task["state"] == "ready" and task["part_of"] is None and not asked["word"]:
            store.looks.given(db, task, now)
        else:
            kept.put(db, task["id"], "working", now, **tasks.brought_back(task))
    else:
        if asked["say"]:
            db.execute("UPDATE tasks SET note = ? WHERE id = ?", (asked["say"], task["id"]))
            _rest(db, task, 0, rows, ("note",))
        why = {"nothing": "no_reply", "done": "done"}[outcome]
        # What is closed together with the task that it is a part of stays with that one.
        leads = task["part_of"] if task["part_of"] in asked["tasks"] else None
        if asked["look"] is not None:
            # Nobody has said so but a run that nobody watched, so it can be brought back.
            kept.put(db, task["id"], "aside", now, part_of=leads, why=why)
            return
        # What the daily pass finds to be answered keeps the word with which it was set aside.
        kept.put(db, task["id"], "closed", now, part_of=leads,
                 **({} if asked["writer"] == "pass" else {"why": why}))
        changes.made(db, now, program, "task_closed", task["job"], str(task["id"]))


# What the person says of a task themselves.

def ask(store, job: str, task: int | str, word: str | None, now: float, way: str) -> dict:
    """Have an agent look at an open task because the person wants a reply to it, or with `word`
    another one than the last: what they say is kept with that reply. -> the task, as the list gives
    it. It is `working` where an agent asks for work, and else it stays what it is until one does
    (`jobos.server.looks`).

    A task that is part of another one is looked at with that one. Where somebody is at work on a
    look at the task and nothing is said, nothing changes. Refused are 400 `bad_request` and 400
    `too_long`, for what is no `word`; 404 `no_task`; 409 `closed`, for a task that is off the list;
    and 409 `not_allowed` for a promise, and for a word where no reply is that they could mean."""
    said = _text({"word": word}, "word") or ""
    _short_enough("`word`", "text", said)
    store.looks.over(job)       # what they ask for now is no part of a try that is over
    with store.transaction() as db:
        row = _found(store, job, task)
        if row["part_of"] is not None:
            row = _found(store, job, row["part_of"])
        if no := chores.no_reply(row):
            raise Refused(409, "not_allowed", no)
        if row["state"] in ("aside", "closed"):
            raise Refused(409, "closed", f"Task {row['id']} is off the list. Open it again, and "
                                         "then ask for a reply.")
        if said and not _sent_back(db, row["id"], said, now):
            raise Refused(409, "not_allowed",
                          f"Task {row['id']} has no reply that could be sent back.")
        if said or not store.looks.has(row["id"]):
            store.looks.asked(db, row, now, anew=bool(said))
            changes.made(db, now, way, "task_asked", job, str(row["id"]))
        return tasks._task(_found(store, job, row["id"]))


def wait(store, job: str, task: int | str, whom: str, now: float, way: str) -> dict:
    """Have the person wait for the answer of `whom` in a task, from whatever state. -> the task, as
    the list gives it.

    `way` is the way by which the request came, as the record of changes names it. Refused are 400
    `bad_request`, where `whom` is no line of 1 to `NAME` characters, and 404 `no_task`.
    """
    name = _whom(whom, "`whom`")
    with store.transaction() as db:
        store.tasks.wait(db, _found(store, job, task), name, now, way)
        return tasks._task(_found(store, job, task))


def wrong(store, job: str, task: int | str, now: float, way: str) -> dict:
    """Keep that the person called the reply to a task wrong. -> the task, as the list gives it.

    That is the reply that they sent, whichever call wrote it, and of two that they sent the later
    one. Where they sent none it is the one that was written last, with all that there is to choose
    from. A task that is part of another one has the reply of that one.
    Nothing else changes with it, and a second time changes nothing. Refused are 404 `no_task`, and
    409 `not_allowed` where the task never had a reply.
    """
    with store.transaction() as db:
        row = _found(store, job, task)
        leads = row["part_of"] or row["id"]
        last = db.execute("SELECT id, state, wrong_at FROM drafts WHERE task = ?1 AND round = "
                          "(SELECT round FROM drafts WHERE task = ?1 "
                          "ORDER BY state = 'sent' DESC, round DESC LIMIT 1)", (leads,)).fetchall()
        if not last:
            raise Refused(409, "not_allowed",
                          f"Task {row['id']} never had a reply that could be wrong.")
        meant = [draft for draft in last if draft["state"] == "sent"] or last
        if any(draft["wrong_at"] is None for draft in meant):
            db.executemany("UPDATE drafts SET wrong_at = ? WHERE id = ?",
                           [(now, draft["id"]) for draft in meant])
            changes.made(db, now, way, "draft_wrong", job, str(leads))
        return tasks._task(row)


# Asking.

def rests_on(db, task: int, round: int) -> list[dict]:
    """What one round of the replies of a task rests on, in the order in which it is shown: the
    `number` and the `kind` of each, the `quote` in the words of the place itself, `at` which moment
    and on which `client` it was said or stood, on which `side` of a meeting, the `title` of the
    note or of the window, and the `note`, the `statement` or the `message`. What a kind has not is
    None. The title of a note and the client of a statement, which is that of its meeting, are read
    now, and are None once the note or the statement is gone. Round 0 is what rests on something
    without being a reply: what is missing for one, what is to be done, and why none is needed.

    A message that its author has deleted since has no `quote` any more, and `gone`, which is True.
    What somebody took back is shown to nobody again, and what rests on it stays."""
    gone = {row["id"] for row in db.execute(
        "SELECT m.id FROM tasks t JOIN messages m ON m.job = t.job AND m.source = t.source "
        "AND m.conversation = t.conversation WHERE t.id = ? AND m.gone_at IS NOT NULL", (task,))}
    rows = db.execute(
        "SELECT s.number, s.kind, s.quote, s.at, "
        "CASE s.kind WHEN 'statement' THEN t.client ELSE s.client END AS client, s.side, "
        "CASE s.kind WHEN 'note' THEN n.title ELSE s.title END AS title, s.note, s.statement, "
        "s.message FROM draft_sources s LEFT JOIN notes n ON n.job = s.job AND n.id = s.note "
        "LEFT JOIN statements t ON t.job = s.job AND t.id = s.statement "
        "WHERE s.task = ? AND s.round = ? ORDER BY s.number", (task, round))
    return [{**row, "quote": "", "gone": True} if row["message"] in gone else dict(row)
            for row in rows]


def of(db, task: int) -> list[dict]:
    """The drafts of a task, the oldest first. Each has the keys that `Tasks.draft` answers, and

    - `round`, which call wrote it, `label`, its choice, and `writer`, one of `WRITERS`, or "" for
      one that `Tasks.draft` stored;
    - `loose`, its words that stand in nothing of what the writer had;
    - `back`, what the person said of it when they sent it back, `{"word", "at"}`, or None, and
      `wrong`, whether they called it wrong;
    - `gone`, when its words were taken out, or None. Its `text` is empty from then on;
    - `read`, the id of the newest message that its writer was given, or "" where nobody said so.
      What has a later id was written since, whenever it was read;
    - `rests_on`, as the function of that name gives it. `Tasks.draft` takes no sources.
    """
    rows = db.execute("SELECT * FROM drafts WHERE task = ? ORDER BY id", (task,)).fetchall()
    resting = {number: rests_on(db, task, number)
               for number in {row["round"] for row in rows if row["writer"]}}
    return [{**tasks._draft(row), "round": row["round"], "label": row["label"],
             "writer": row["writer"], "loose": json.loads(row["loose"]),
             "back": {"word": row["back"], "at": row["back_at"]} if row["back"] else None,
             "wrong": row["wrong_at"] is not None, "gone": row["gone_at"], "read": row["read"],
             "rests_on": resting.get(row["round"], [])}
            for row in rows]


def for_chat(store, root: Path, job: str, task: int | str, by: Clock) -> dict:
    """What an agent in a chat with the person is given of one task, before it writes a reply: what
    `rests.given` gives, and with it

    - `stands`, where the task stands: its `state`, `why`, `who` has it and `whom` the person waits
      for, `what` is asked, what is `missing` and `to_do`, `by` which day, and in `rests_on` what
      the last two rest on;
    - `drafts`, the replies that await the person, as `of` gives them but for `rests_on`;
    - `rests_on`, what these rest on, which is the same for all of them;
    - `word`, where the person sent the last reply back and none has come since: what they said, and
      that reply, `{"word", "text"}`, else None;
    - `seen`, which goes back with the reply (`seen`).

    A task that is part of another one is given as that one, with all that belongs to it. The whole
    answer has `rests.MOST` characters. These five come first, with `QUOTED` characters of a
    passage, and what `rests.given` gives has the room that is left.
    """
    kept = store.tasks
    with store.transaction() as db:
        row = kept._found(job, task)
        if row["part_of"] is not None:
            row = kept._found(job, row["part_of"])
        # Before the words are read: what is written meanwhile then counts as not seen.
        was = seen(db, row)
        whole = kept.task(job, row["id"])
    replies = rests.replies(store, job, whole["drafts"])
    numbers = [whole["id"], *(part["id"] for part in whole["parts"])]
    ready = [one for one in replies if one["state"] == "ready"]
    stands = {key: whole[key] for key in ("state", "why", "who", "whom", "what", "missing", "to_do",
                                          "by")}
    own = {"stands": {**stands, "rests_on": _in_part(whole["rests_on"])},
           "drafts": [{key: one[key] for key in one if key != "rests_on"} for one in ready],
           "rests_on": _in_part(ready[0]["rests_on"]) if ready else [],
           "word": _back(replies), "seen": was}
    room = rests.MOST - rests._size(own)
    return {**rests.given(store, root, job, numbers, by, room), **own}


def for_look(store, root: Path, job: str, look: int, by: Clock) -> dict:
    """What a look is given (`jobos.server.looks`): what `rests.given` gives of the tasks that it
    has to settle, and `word` as in `for_chat`, where the person sent back the reply to one of them.
    All of it has `rests.MOST` characters.

    What was asked in the conversation since the look was handed out belongs to it from now on. The
    records keep with the look what it was given, so the answer has no `seen`. Refused are 404
    `no_look`, and 409 `closed` where the look is over."""
    with store.transaction() as db:
        row = store.looks.of(job, look)
        was = seen(db, row)
        tasks = [store.tasks.task(job, task) for task in store.looks.goes_on(db, job, look, was)]
    own = {"word": next(filter(None, (_back(rests.replies(store, job, task["drafts"]))
                                      for task in tasks)), None)}
    # What is part of one of them can be from another chat, with the older message. The first task
    # says which chat is given.
    tasks.sort(key=lambda task: task["conversation"] != row["conversation"])
    given = rests.given(store, root, job, [task["id"] for task in tasks], by,
                        rests.MOST - rests._size(own))
    del given["seen"]
    return {**given, **own}


def _back(replies: list[dict]) -> dict | None:
    """Where the person sent the last reply back and none has come since, what they said and that
    reply."""
    last = [one for one in replies if one["round"] == replies[-1]["round"] and one["back"]]
    return {"word": last[0]["back"]["word"], "text": last[0]["text"]} if last else None


def _in_part(things: list[dict]) -> list[dict]:
    """The newest of the things that something rests on, as many as one result can name, each with
    the beginning of its passage."""
    return [{**one, "quote": rests._cut(one["quote"], QUOTED)} for one in things[-RESTS:]]
