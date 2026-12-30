"""The message by which the person is told that a reply to a colleague is ready: what it says.

An agent writes the reply and stores it with what it rests on (`jobos.server.drafts`). What an agent
says of that by itself can differ from what it stored: Friday, where the reply has Thursday. So no
word of its own account ever reaches the person. The server writes the message (`text`) from the
rows that the page shows too, and a program of the agent sends it as it is.

What somebody else wrote stands in the message under their name, on one line and in quotation marks
(`_quoted`). A break in it begins no line, and no sign in it ends the quotation, so it is never
taken for a word of JobOS. The reply is given whole, as it was stored, and is the last thing before
the closing line: the person has passed what it rests on when they reach it.
"""

from __future__ import annotations

import unicodedata
from datetime import date, timedelta

from jobos.server import digest, rests
from jobos.server.clock import Clock

ASKED = 600
"""How many characters of the messages that a reply answers stand in its message, all together. Of
several long ones each is cut to an equal share."""

RESTS = 1200
"""The same of the passages on which a reply rests. Together with a reply as long as one may be, a
usual message then stays below the 4,096 characters that a messenger sends in one piece."""

FIRST = 80
"""How many characters of a message a list has, where nobody said what is asked in it."""

LINE = 80
"""How many characters are given of a name, of the title of a chat, a window or a note, and of the
word with which the person sent a reply back."""

LISTED = 12
"""How many tasks a list has. What is over is one line with their number."""

_SIDES = {"me": "you", "them": "the others"}
"""Who said something in a meeting, as the page names them (`pagefiles/tasks.js`)."""

_NOTHING = "It rests on nothing that is recorded."

_ENDS = dict.fromkeys(map(ord, '"\u201c\u201d\u201e\u201f\u00ab\u00bb\u2033\u301d\u301e\uff02'),
                      "'")
"""Every sign that can be read as the end of what stands in quotation marks."""

_TURNS = ("LRE", "RLE", "LRO", "RLO", "PDF", "LRI", "RLI", "FSI", "PDI")
"""The kinds of signs that change the direction of what stands behind them, also beyond the words of
whoever wrote them."""


# What others wrote

def _line(text: str, most: int | None = None) -> str:
    """A text on one line, without signs that nobody sees and that move or hide what stands around
    them. Where it is longer than `most`, it is cut and says so."""
    line = " ".join("".join(sign for sign in " ".join(text.split())
                            if unicodedata.category(sign) != "Cc"
                            and unicodedata.bidirectional(sign) not in _TURNS).split())
    return line if most is None else rests._cut(line, most)


def _quoted(text: str, most: int | None = None) -> str:
    """The words of somebody else between quotation marks, which stand at both ends and nowhere in
    between."""
    line = _line(text, most)
    return f'"{line.translate(_ENDS)}"' if line else "(no words)"


def _shared(texts: list[str], most: int) -> list[str]:
    """Several such passages, which have so many characters together."""
    lines = [_line(text) for text in texts]
    return [_quoted(line, room) for line, room
            in zip(lines, digest._parts([len(line) for line in lines], most))]


def _sentence(text: str) -> str:
    """The words of an agent on one line, with a period behind them where they have no end."""
    line = _line(text)
    return line if line[-1:] in tuple(".!?\u2026") else f"{line}."


# When and where

def _near(day: date, today: date) -> str:
    """A day in a few words: "" for today, by its name as long as that can mean no other one, and
    then by its date."""
    if day == today:
        return ""
    if timedelta() < today - day < timedelta(days=7):
        return f"{day:%A}"
    return _dated(day, today)


def _dated(day: date, today: date) -> str:
    return f"{day.day} {day:%B}" + (f" {day.year}" if day.year != today.year else "")


def _when(moment: float, by: Clock, now: float) -> str:
    """A moment as somebody would name it: the time, with the day before it where that is not
    today."""
    return f"{_near(by.date(moment), by.date(now))} {by.written(moment, '%H:%M')}".strip()


def _by(task: dict, by: Clock, now: float) -> str:
    """By when something is to be done, where a day was named."""
    if not task["by"]:
        return ""
    day = date.fromisoformat(task["by"])
    return f" by {day:%A}, {_dated(day, by.date(now))}"


def _place(thing: dict, authors: dict[str, str], by: Clock, now: float) -> str:
    """Where a thing stands on which a reply rests. `authors` has who wrote each message of the
    chat. A thing from a meeting can have `begins`, when that meeting began."""
    kind, moment = thing["kind"], thing["at"]
    title = f", {_quoted(thing['title'], LINE)}" if thing["title"] else ""
    when = "" if moment is None else _when(moment, by, now)
    if kind == "screen":
        return f"your screen, {when}{title}"
    if kind == "chat":
        author = authors.get(thing["message"])
        return f"this chat, {when}" + (f", {author}" if author else "")
    if kind == "note":
        day = "" if moment is None else _near(by.date(moment), by.date(now)) or "today"
        return (f"the record of {day}" if day else "a note") + title
    if not thing["side"]:
        return "a statement of the memory"
    where = f"a meeting, {when}" if thing.get("begins") is None else \
        f"the meeting of {_when(thing['begins'], by, now)}, at {by.written(moment, '%H:%M')}"
    return f"{'a statement from ' if kind == 'statement' else ''}{where}, {_SIDES[thing['side']]}"


# The parts of a message, each a list of lines

def _ready(task: dict) -> list[dict]:
    """The replies of a task that await the person: one, or several to choose from."""
    return [draft for draft in task["drafts"] if draft["state"] == "ready"]


def _asked(task: dict, by: Clock, now: float) -> list[tuple[int, str, str, str]]:
    """The messages that a task is about, the one that leads first: the number of each, who wrote
    it, when, and its words. A part of the task can be in another chat. Of such a one the task has
    the beginning of the words alone."""
    there = {said["id"]: said for said in (*task["earlier"], *task["later"])}
    found = []
    for one in (task, *task["parts"]):
        here = one["conversation"] == task["conversation"]
        said = task["asked"] if one is task else there.get(one["message"]) if here else None
        when = _when(said["sent"] / 1000, by, now) if said else "" if here else "in another chat"
        found.append((one["id"], _line(one["author"], LINE), when, (said or one)["text"]))
    return found


def _chat(task: dict) -> str:
    """In which chat it was asked, where that is not one of two people. The reply goes into that
    chat, and whoever asks can write in several."""
    title = _line(task["title"])
    if task["kind"] == "two" or title in ("", _line(task["author"])):
        return ""
    return f" in {_quoted(title, LINE)}"


def _head(job: dict, task: dict, by: Clock, now: float, again: str) -> list[str]:
    """Which task it is, and what was asked, by whom and when."""
    asked = _asked(task, by, now)
    numbers = [str(number) for number, *_ in asked]
    which = f"{job['slug']}, task {numbers[0]}" if len(numbers) == 1 else \
        f"{job['slug']}, tasks {', '.join(numbers[:-1])} and {numbers[-1]}"
    said = []
    for (_, name, when, _), words in zip(asked, _shared([one[-1] for one in asked], ASKED)):
        said += [f"{name}{'' if said else f' asks{_chat(task)}'}{when and f', {when}'}:", words]
    if again:
        return [f"{which} again, after your '{_line(again, LINE)}'.", *said]
    if task["replaces"]:
        return [f"{which}, in the place of {task['replaces']}: {asked[0][1]} has changed the "
                "message.", *said]
    return [f"{which}. {said[0]}", *said[1:]]


def _sources(task: dict, things: list[dict], by: Clock, now: float) -> list[str]:
    """What a reply rests on, or what is missing for one or to be done, by the numbers that the
    page has too. A promise that is said beside what is to be done is not repeated where it is
    all."""
    if not things or task["to_do"] and all(thing.get("promised") for thing in things):
        return []
    said = [*task["earlier"], *filter(None, [task["asked"]]), *task["later"]]
    authors = {one["id"]: "you" if one["own"] else _line(one["author"], LINE) for one in said}
    return ["It rests on", *(
        f"{thing['number']}. {_place(thing, authors, by, now)}: "
        f"{'deleted by its author' if thing.get('gone') else words}"
        for thing, words in zip(things, _shared([thing["quote"] for thing in things], RESTS)))]


def _came_since(task: dict, reply: dict) -> int:
    """How many messages somebody else wrote after the last one that the writer of a reply was
    given, as the page counts them. One that its author deleted is none."""
    return sum(not said["own"] and not said.get("gone")
               and (said["id"] > reply["read"] if reply["read"]
                    else said["sent"] / 1000 > reply["created"]) for said in task["later"])


def _to_know(task: dict, replies: list[dict], things: list[dict]) -> list[str]:
    """What to know of a reply before it is read."""
    loose = list(dict.fromkeys(word for reply in replies for word in reply["loose"]))
    since = _came_since(task, replies[0])
    return [line for line, holds in (
        (f"In none of these: {_line(', '.join(loose))}", loose),
        (f"{since} message{'s' if since != 1 else ''} came after this reply was written.", since),
        (_NOTHING, not things and len(replies) == 1)) if holds]


def _whole(job: dict, task: dict, by: Clock, now: float, again: str) -> list[list[str]]:
    """The message about one task."""
    replies = _ready(task)
    things = replies[0]["rests_on"] if replies else task["rests_on"]
    blocks = [_head(job, task, by, now, again)]
    if task["missing"] and not replies:
        blocks.append([f"I have no reply for this. Not known: {_sentence(task['missing'])}"])
    if task["to_do"]:
        blocks.append([f"To do{_by(task, by, now)}: {_sentence(task['to_do'])}", *(
            f"You promised it in the meeting of {_when(thing['begins'], by, now)} too."
            for thing in things if thing.get("promised"))])
    blocks.append(_sources(task, things, by, now))
    if replies:
        blocks.append(_to_know(task, replies, things))
    with_me = f"To work on it with me, answer \"let's do {task['id']}\"."
    if len(replies) > 1:
        blocks += [[f"If {_line(reply['label'])}:", reply["text"]] for reply in replies]
        blocks.append([("" if things else f"{_NOTHING} ")
                       + "Copy one of them into the chat yourself, or answer here."])
    elif replies:
        blocks += [["Your reply until then:" if task["to_do"] and task["by"] else "Your reply:"],
                   [replies[0]["text"]]]
        blocks.append(["Copy it into the chat yourself. " + (with_me if task["to_do"] else (
            f"Or answer here: \"{task['id']} shorter\", \"{task['id']} no reply\", or what is "
            "wrong."))])
    elif task["missing"]:
        blocks.append(["Answer here with what you know, and I write the reply."])
    elif task["to_do"]:
        blocks.append([with_me])
    return blocks


def _listed(job: dict, tasks: list[dict], by: Clock, now: float) -> list[str]:
    """The message about several tasks: a line for each."""
    lines = [f"{job['slug']}: {len(tasks)} tasks are yours."]
    for task in tasks[:LISTED]:
        ready, says = _ready(task), task["what"] or task["to_do"]
        lines.append(" ".join(filter(None, (
            f"{task['id']}  {_line(task['author'], LINE)}:",
            _sentence(says) if says else f"{_quoted(task['text'], FIRST)}.",
            "Something is missing." if task["missing"] and not ready else "",
            f"To do{_by(task, by, now)}." if task["to_do"] else "",
            "A reply is ready." if ready else ""))))
    if len(tasks) > LISTED:
        lines.append(f"and {len(tasks) - LISTED} more")
    return [*lines, "Read them on the page of JobOS under Tasks, or answer here with a number."]


def text(job: dict, tasks: list[dict], by: Clock, now: float, again: str = "",
         last: str = "") -> str:
    """The message about these tasks of a job, each as `Tasks.task` gives it. One is told whole, and
    several are a list. The times are those of the clock `by`, as somebody names them at the moment
    `now`. `again` is the word with which the person sent the reply before this one back, and
    `last`, such as "20 of 20", says that no look of this day comes after the one that it is about.

    A thing on which a task rests can have two keys more than `Tasks.task` gives: `begins`, when its
    meeting began, and beside that `promised`, where the person promised in it what is to be done.
    Without them the message says less, and nothing that is wrong."""
    blocks = [_listed(job, tasks, by, now)] if len(tasks) > 1 else \
        _whole(job, tasks[0], by, now, again)
    if last:
        blocks.append([f"That was look {last} for today. More can be asked for on the page."])
    return "\n\n".join("\n".join(block) for block in blocks if block)
