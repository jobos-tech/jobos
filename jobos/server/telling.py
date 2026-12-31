"""The message by which the person is told that a reply to a colleague is ready: what it says, and
when it goes.

An agent writes the reply and stores it with what it rests on (`jobos.server.drafts`). What an agent
says of that by itself can differ from what it stored: Friday, where the reply has Thursday. So no
word of its own account ever reaches the person. The server writes the message (`message`) from the
rows that the page shows too, and a program of the agent sends it as it is.

JobOS's own bot in Telegram shows the same (`card`). It has buttons, so nothing in it asks for an
answer in words. It tells of a reply where the person has named no other place (`for_the_bot`).

Who has no messenger has JobOS's icon on the computer that reads the chats. `for_the_icon` gives it
numbers and no word of a chat, because whoever looks at the screen sees a notice.

`due` says which message goes now. It reads the looks of the agent (`jobos.server.looks`), whose
rows also have what became of the message about each. It writes nothing: whoever hands the message
out notes that. Where nothing is ready it says what is wrong, because a silence would look like a
quiet day: that the agent stores nothing, or that nothing is read of the chats.

What somebody else wrote stands in the message under their name, on one line and in quotation marks
(`_quoted`). A break in it begins no line, and no sign in it ends the quotation, so it is never
taken for a word of JobOS. The reply is given whole, as it was stored, and is the last thing before
the closing line: the person has passed what it rests on when they reach it.
"""

from __future__ import annotations

import json
import sqlite3
import unicodedata
from datetime import date, timedelta

from jobos import ring
from jobos.server import clock, digest, meetings, promises, rests, telling_work, workstreams
from jobos.server.clock import Clock
from jobos.server.tasks import FAILING

TOGETHER = 180
"""For how many seconds at the most a message waits for a look that is still at work, so that the
replies of a busy hour come together. One that the person asked for in a chat does not wait."""

AGAIN = (60, 300)
"""How many seconds after a message could not be sent it goes out again, the first time and the
second. After that the list alone has what it said."""

KEPT = 72 * 3600
"""For how many seconds after its end a look is told of. An agent that asks for nothing over a
weekend has on Monday what was ready on Friday, and nothing that is older."""

IN_A_ROW = 3
"""How many looks one after the other have to store nothing before the person is told of it."""

SILENT = 1800
"""For how many seconds nothing was read of the chats when the person is told of it, and how long
they have been at work when they are told that something is wrong."""

TRIES = 300
"""For how many seconds after its last delivery a reader counts as one that tries to read. It
delivers once a minute, and one that was switched off delivers nothing."""

ASKED = 600
"""How many characters of the messages that a reply answers stand in its message, all together. Of
several long ones each is cut to an equal share."""

RESTS = 1200
"""The same of the passages on which a reply rests. Together with a reply as long as one may be, a
usual message then goes in one piece."""

PIECE = 3800
"""How many characters one piece of a message has at the most, as `_size` counts them. Telegram
takes 4,096, and whoever sends a piece sets the replies in it off with signs of its own."""

FIRST = 80
"""How many characters of a message a list has, where nobody said what is asked in it."""

LINE = 80
"""How many characters are given of a name, of the title of a chat, a window or a note, and of the
word with which the person sent a reply back."""

FEW, SHORT = 3, 3000
"""Of how many tasks at the most a message tells each one whole, and how many characters it may have
then. Whoever reads it on a telephone has the replies there, and a messenger such as ntfy sends so
long a text in one piece. With more of either the message is a list."""

APART = "\u2014" * 3
"""The line between two tasks of such a message. No messenger takes it for a sign of its own."""

LISTED = 12
"""How many tasks a list has. What is over is one line with their number."""

_SIDES = {"me": "you", "them": "the others"}
"""Who said something in a meeting, as the page names them (`pagefiles/tasks.js`)."""

_NOTHING = "It rests on nothing that is recorded."

_MORE = "The page of JobOS says more, under Tasks."

_FAULTS = {
    "signed_out": ("Teams asks you to sign in",
                   'The tab of the reader stands in the group "JobOS" of your Chrome.'),
    "not_connected": ("your Chrome is closed or does not answer", _MORE),
}
"""Why nothing is read, by the word of the reader (`jobos/client/reader/run.py`), and what helps. Of
every other word the page has the sentence. The reader's own can hold what stood in the browser, and
nothing of a chat goes into such a message."""

_COUNTS = ("one", "two", "three", "four", "five", "six", "seven", "eight", "nine", "ten", "eleven",
           "twelve")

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
    the beginning of the words alone. A promise that is part of it is no message, and nobody asks
    for it (`_promised`)."""
    there = {said["id"]: said for said in (*task["earlier"], *task["later"])}
    found = []
    for one in (task, *task["parts"]):
        if promises.is_one(one):
            continue
        here = one["conversation"] == task["conversation"]
        said = task["asked"] if one is task else there.get(one["message"]) if here else None
        when = _when(said["sent"] / 1000, by, now) if said else \
            "" if here or not one["conversation"] else "in another chat"
        found.append((one["id"], _line(one["author"], LINE), when, (said or one)["text"]))
    return found


def _chat(task: dict) -> str:
    """In which chat it was asked, where that is not one of two people. The reply goes into that
    chat, and whoever asks can write in several."""
    title = _line(task["title"])
    if task["kind"] == "two" or title in ("", _line(task["author"])):
        return ""
    return f" in {_quoted(title, LINE)}"


def _title(job: dict, tasks: list[dict]) -> str:
    """How a message about these tasks begins: with the one that it tells whole and the messages
    that are part of it, or with how many a list has."""
    if len(tasks) > 1:
        return f"{job['slug']}: {len(tasks)} tasks are yours"
    [task] = tasks
    numbers = [str(one["id"]) for one in (task, *task["parts"]) if not promises.is_one(one)]
    return f"{job['slug']}, task {numbers[0]}" if len(numbers) == 1 else \
        f"{job['slug']}, tasks {', '.join(numbers[:-1])} and {numbers[-1]}"


def _head(job: dict, task: dict, by: Clock, now: float) -> list[str]:
    """Which task it is, and what was asked, by whom and when."""
    if promises.is_one(task):
        return _as_promised(job, task, by, now)
    asked, again, which = _asked(task, by, now), task.get("again"), _title(job, [task])
    said = []
    for (_, name, when, _), words in zip(asked, _shared([one[-1] for one in asked], ASKED)):
        said += [f"{name}{'' if said else f' asks{_chat(task)}'}{when and f', {when}'}:", words]
    if again:
        return [f"{which} again, after your '{_line(again, LINE)}'.", *said]
    if task["replaces"]:
        return [f"{which}, in the place of {task['replaces']}: {asked[0][1]} has changed the "
                "message.", *said]
    return [f"{which}. {said[0]}", *said[1:]]


def _as_promised(job: dict, task: dict, by: Clock, now: float) -> list[str]:
    """The same of a task that is no message: what the person promised, and where."""
    which, said = f"{job['slug']}, task {task['id']}", task["promised"]
    if said is None:
        return [f"{which}. The statement is no longer in the memory."]
    is_one = task["why"] != promises.NO_PROMISE
    place = promises.where(said, lambda moment: _when(moment, by, now))
    return [f"{which}. {'You promised it' if is_one else 'It was noted as a promise of yours'}, "
            f"{_line(place)}:", _line(said["text"], ASKED),
            *([f"in the words: {_quoted(said['quote'], ASKED)}"] if said["quote"] else []),
            *(["Noted by your agent, not checked by you."]
              if is_one and said["standing"] == "unread" else [])]


def _sources(task: dict, things: list[dict], by: Clock, now: float) -> list[str]:
    """What a reply rests on, or what is missing for one or to be done, by the numbers that the
    page has too. A promise that is said beside what is to be done is not repeated where it is
    all."""
    if not things or task["to_do"] and len(things) == 1 and things[0].get("promised"):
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
    since, others = _came_since(task, replies[0]), task.get("knows")
    if others:
        others = workstreams.named(others, lambda title: _quoted(title, LINE))
    return [line for line, holds in (
        (f"In none of these: {_line(', '.join(loose))}", loose),
        (f"{since} message{'s' if since != 1 else ''} came after this reply was written.", since),
        (f"This reply was written in a chat that also has tasks from {others}. Look that nothing "
         "of them is in it before you send it.", others),
        (_NOTHING, not things and len(replies) == 1)) if holds]


def _promised(task: dict, things: list[dict], by: Clock, now: float) -> list[str]:
    """In which meetings the person promised the same thing: one in which the statement was made on
    which what is to be done rests, or whose promise is part of the task."""
    begins = [thing["begins"] for thing in things if task["to_do"] and thing.get("promised")]
    begins += [part["promised"]["began"] for part in task["parts"] if part.get("promised")]
    return list(dict.fromkeys(f"You promised it in the meeting of {_when(moment, by, now)} too."
                              for moment in begins if moment is not None))


def _whole(job: dict, task: dict, by: Clock, now: float, answers: bool = True) -> list[list[str]]:
    """The message about one task. `answers` says that whoever reads it can answer the agent there,
    as in a chat with it."""
    replies = _ready(task)
    things = replies[0]["rests_on"] if replies else task["rests_on"]
    blocks = [_head(job, task, by, now)]
    if task.get("came"):
        blocks.append(telling_work.lines(task["came"], by, now))
    if task["missing"] and not replies:
        none = "I have no reply for this." if answers else "There is no reply for this yet."
        blocks.append([f"{none} Not known: {_sentence(task['missing'])}"])
    to_do = [f"To do{_by(task, by, now)}: {_sentence(task['to_do'])}"] if task["to_do"] else []
    blocks.append([*to_do, *_promised(task, things, by, now)])
    blocks.append(_sources(task, things, by, now))
    if replies:
        blocks.append(_to_know(task, replies, things))
    with_me = f"To work on it with me, answer \"let's do {task['id']}\"."
    if len(replies) > 1:
        blocks += [[f"If {_line(reply['label'])}:", Reply(reply["text"])] for reply in replies]
        blocks.append([("" if things else f"{_NOTHING} ") + "Copy one of them into the chat "
                       f"yourself{', or answer here' if answers else ''}."])
    elif replies:
        blocks.append(["Your reply until then:" if task["to_do"] and task["by"] else "Your reply:",
                       "", Reply(replies[0]["text"])])
        or_else = with_me if task["to_do"] else (
            f"Or answer here: \"{task['id']} shorter\", \"{task['id']} no reply\", or what is "
            "wrong.")
        blocks.append([f"Copy it into the chat yourself.{f' {or_else}' if answers else ''}"])
    elif task["missing"] and answers:
        blocks.append(["Answer here with what you know, and I write the reply."])
    elif task["to_do"] and answers:
        blocks.append([with_me])
    return blocks


def card(job: dict, task: dict, by: Clock, now: float) -> list[str]:
    """What the message says about one task, for a bot that takes words and marks apart and has
    buttons in the place of an answer: its texts in their order, and among them each reply that
    awaits the person as a `Reply`. Of a task that is off the list it is what was asked."""
    is_off = task["state"] in ("aside", "closed")
    blocks = [_head(job, task, by, now)] if is_off else _whole(job, task, by, now, answers=False)
    parts = []
    for block in filter(None, blocks):
        for line in block:
            parts += [line, "\n"]
        parts.append("\n")
    return parts[:-2]


def _listed(job: dict, tasks: list[dict], by: Clock, now: float) -> list[str]:
    """The message about several tasks: a line for each."""
    lines = [f"{_title(job, tasks)}."]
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


class Reply(str):
    """The words of a reply in the block of a message, as they were stored: the last thing in
    it."""


def message(job: dict, tasks: list[dict], by: Clock, now: float, last: str = "") -> dict:
    """The message about these tasks of a job (`_blocks`), as whoever sends it is given it: `text`
    and `exact`, as `_as_sent` has them, and in `pieces` the same of each piece where the message is
    longer than a messenger takes."""
    return in_pieces(_title(job, tasks), _blocks(job, tasks, by, now, last))


def in_pieces(title: str, blocks: list[list[str]]) -> dict:
    """A message of these blocks that begins with this title, in the form of `message`."""
    pieces = [_as_sent(piece) for piece in _pieces(title, blocks)]
    return {**_as_sent(blocks), **({"pieces": pieces} if len(pieces) > 1 else {})}


def _blocks(job: dict, tasks: list[dict], by: Clock, now: float, last: str) -> list[list[str]]:
    """The message about these tasks of a job, each as `Tasks.task` gives it. One is told whole, a
    few short ones are too, one after the other (`FEW`, `SHORT`), and otherwise they are a list. The
    times are those of the clock `by`, as somebody names them at the moment `now`. `last`, such as
    "20 of 20", says that no look of this day comes after the one that it is about.

    A task can have three keys more than `Tasks.task` gives: `again`, the word with which the person
    sent the reply before this one back, `came`, what their agent did at the task before
    (`telling_work.came`), and `knows`, the other conversations from which the chat has tasks that
    wrote the reply (`Workstreams.knows`). A thing on which it rests can have two: `begins`, when
    its meeting began, and beside that `promised`, where the person promised in it what is to be
    done. Without them the message says less, and nothing that is wrong."""
    _, *blocks = (block for task in tasks[:FEW]
                  for block in ([APART], *_whole(job, task, by, now)) if block)
    if len(tasks) > FEW or len(tasks) > 1 and _size(_joined(blocks)) > SHORT:
        blocks = [_listed(job, tasks, by, now)]
    if last:
        blocks.append([_last_look(last)])
    return blocks


def _last_look(which: str) -> str:
    """That no look of this day comes after the one that a message is about, such as "20 of 20"."""
    return f"That was look {which} for today. More can be asked for on the page." if which else ""


def _joined(blocks: list[list[str]]) -> str:
    return "\n\n".join("\n".join(block) for block in blocks)


# What a messenger takes

def _size(text: str) -> int:
    """How long a text is for a messenger. Telegram counts a sign for which UTF-16 needs two units,
    such as a smiley, as two."""
    return len(text.encode("utf-16-le")) // 2


def _pieces(title: str, blocks: list[list[str]]) -> list[list[list[str]]]:
    """A message that begins with this title, in as many pieces as `PIECE` makes necessary. Each one
    says in its first line which it is of how many. A reply stands whole in one with what introduces
    it, and only one that no piece could hold goes over two."""
    if _size(_joined(blocks)) <= PIECE:
        return [blocks]
    room = max(PIECE - _size(f"{title} (99 of 99)\n\n"), PIECE // 2)
    pieces: list[list[list[str]]] = [[]]
    for block in blocks:
        for part in _within(block, room):
            if pieces[-1] and _size(_joined([*pieces[-1], part])) > room:
                pieces.append([])
            pieces[-1].append(part)
    which = [f"{title} ({number} of {len(pieces)})" for number in range(1, len(pieces) + 1)]
    [head, *more], *others = pieces
    first = [f"{which[0]}{head[0].removeprefix(title)}", *head[1:]]
    return [[first, *more], *([[line], *piece] for line, piece in zip(which[1:], others))]


def _within(block: list[str], room: int) -> list[list[str]]:
    """A block as pieces with so much room can have it: whole, or cut at the ends of its lines."""
    *before, last = block if isinstance(block[-1], Reply) else ["\n".join(block)]
    first, *more = _cut(last, room - _size("\n".join([*before, ""])))
    return [[*before, type(last)(first)], *([type(last)(part)] for part in more)]


def _cut(text: str, room: int) -> list[str]:
    """A text in parts of so much room, cut at the end of a line, else between two words, and within
    one that is longer than that."""
    parts = []
    while _size(text) > room:
        fits = len(text.encode("utf-16-le")[:2 * room].decode("utf-16-le", "ignore"))
        at = max(text.rfind("\n", 0, fits + 1), 0) or max(text.rfind(" ", 0, fits + 1), 0)
        parts.append(text[:at or fits])
        text = text[at + 1 if at else fits:]
    return [*parts, text]


def _as_sent(blocks: list[list[str]]) -> dict:
    """A message, or one piece of it, as whoever sends it is given it: its `text`, and in `exact`
    the replies that stand in it, in their order, of which a list has none. Whoever sends it can set
    each off, for a messenger that takes a star or an underscore for a sign of its own, and finds it
    by its lines. So one whose lines stand there a second time is left out."""
    text = _joined(blocks)
    lines = text.split("\n")

    def places(reply: str) -> int:
        own = reply.split("\n")
        return sum(lines[at:at + len(own)] == own for at in range(len(lines)))

    return {"text": text, "exact": [block[-1] for block in blocks if isinstance(block[-1], Reply)
                                    and places(block[-1]) == 1]}


# Which message goes now

def _goes(look: sqlite3.Row, now: float) -> bool:
    """Whether the message about a look that has ended can go: it was never given out, or it could
    not be sent and its time has come again. One of which nobody reported anything does not."""
    return look["told"] is None or (
        look["told"] == "failed" and look["tells"] <= len(AGAIN)
        and now - look["told_at"] >= AGAIN[look["tells"] - 1])


def _about(store, job: str, looks: list[sqlite3.Row]) -> dict[int, sqlite3.Row]:
    """The tasks of which these looks tell the person, by their numbers, each with its look. It is
    the last one at the task, whose result is the one that holds."""
    # A task that is part of another one is not listed. It is told with that one.
    his = {task["id"] for task in store.tasks.tasks(job, "open")
           if task["who"] == "you" and (task["draft"] or task["missing"] or task["to_do"])}
    his -= telling_work.asked(store, job)
    last = store.looks.last_at(job, looks)
    return {number: look for look in looks for number in json.loads(look["tasks"])
            if number in his and last[number] == look["id"]}


def _last(store, job: str, looks: list[sqlite3.Row], now: float) -> tuple[list[int], str]:
    """The number of the look among these after which this day has none any more, unless the person
    asks for one, and which it was, such as "20 of 20". Nothing twice where there is none. The row
    of a reply that an agent wrote in a chat with the person, or before the end of a look, is no
    look of the day: nobody was given it."""
    today = store.looks.today(job, now)
    [newest] = store._one("SELECT MAX(id) FROM looks WHERE job = ? AND (tries > 0 OR how IS NULL)",
                          (job,))
    if 0 < today["used"] == today["most"] and any(look["id"] == newest for look in looks):
        return [newest], f"{today['used']} of {today['most']}"
    return [], ""


def _again(task: dict) -> str:
    """What the person said of the reply that was there before, or "" where they said nothing."""
    before = [draft for draft in task["drafts"] if draft["state"] != "ready"]
    return next((draft["back"]["word"] for draft in before
                 if draft["round"] == before[-1]["round"] and draft["back"]), "")


def for_a_messenger(store, job: str, task: dict) -> dict:
    """A task, as `Tasks.task` gives it, as a message can have it (`message`, `card`)."""
    return _with_more(store, job, _clean(store, job, task))


def _clean(store, job: str, task: dict) -> dict:
    """A task as its message can have it: without what is secret in the words of others, in the
    replies and in what the person said of them, as an agent is given all of that. A messenger keeps
    what goes through it, and the page has everything as it was written."""
    [whole, *parts] = rests.listed(store, job, [task, *task["parts"]], 2 * ASKED)
    if promises.is_one(task) and (said := whole["promised"]):
        [quote] = rests._cleaned([said["quote"] or ""], rests.secrets(store, job))
        whole["promised"] = {**said, "text": whole["text"], "quote": quote}
    words = {part["message"]: part["text"] for part in parts
             if part["conversation"] == task["conversation"]}

    def there(said: list[dict]) -> list[dict]:
        return [{**one, "text": words.get(one["id"], one["text"])} for one in said]
    return {**whole, "parts": parts,
            "asked": task["asked"] and {**task["asked"], "text": whole["text"]},
            "earlier": there(task["earlier"]), "later": there(task["later"]),
            "drafts": rests.replies(store, job, task["drafts"])}


def _with_more(store, job: str, task: dict) -> dict:
    """A task with the keys more that its message can use."""
    task["again"], task["came"] = _again(task), telling_work.came(store, job, task["id"])
    task["knows"] = rests._cleaned(store.workstreams.knows(job, task["id"]),
                                   rests.secrets(store, job))
    for one in (task, *task["drafts"]):
        for thing in one["rests_on"]:
            meeting = store._one("SELECT start FROM meetings WHERE job = ? AND client = ? "
                                 'AND start <= ? AND "end" > ?',
                                 (job, thing["client"], thing["at"], thing["at"])) \
                if thing["side"] else None
            if meeting is not None:
                thing["begins"] = meetings.began(store, thing["client"], meeting["start"])
                thing["promised"] = store._one(
                    "SELECT 1 FROM statements WHERE job = ? AND id = ? AND whose = 'me' "
                    f"AND kind IN {promises.KINDS} AND withdrawn IS NULL",
                    (job, thing["statement"])) is not None
    return task


def due(store, job: str, now: float) -> dict | None:
    """The message that goes to the person now, for an agent that can send one, or None. It is asked
    for within the transaction that hands it out, after that has handed out the look that is due.

    `looks` are the numbers of the looks that it tells of, which are to be noted as told, `text` is
    the message, and `exact` has the replies that stand in it, as they were stored. Where the
    message is longer than a messenger takes, `pieces` has it cut (`PIECE`), each piece with a
    `text` and an `exact` of its own, to be sent one after the other in the place of the whole.

    A look is told of once it has ended, and of its tasks those that are the person's by then: not
    one for which no reply is needed, and none that they have settled. A reply that is ready while
    its look goes on with another task is told at once, and the end of the look brings what is left.
    Any other message waits while a look is at work, `TOGETHER` at the most, and goes with one that
    does not wait. What an agent wrote in a chat with the person goes by itself and at once, because
    they are there and wait for it. What was given out is not given out again, also where nobody
    reported whether it was sent: the same message twice would make the person doubt each number.
    One that could not be sent comes again, twice (`AGAIN`).

    What the agent asks that works the tasks of the job goes before all of that
    (`jobos.server.telling_work`). A message that tells of its turns names them in `turns`.

    Where nothing is ready, the message says what is wrong, once for each fault and only to somebody
    who has been at work for a while. Where nothing is read of the chats, no look is told of. The
    answer has a whole number in `fault` then, which is to be kept in `meta` as `looks_fault:` and
    the job: the last fault of which the person was told.

    After all of that comes what has waited for a day (`jobos.server.once_more`), whose message has
    what is to be noted under `again`."""
    from jobos.server import once_more      # which makes its message with what stands here

    return telling_work.due(store, job, now) or _news(store, job, now) \
        or _wrong(store, job, now) or once_more.due(store, job, now)


def _ripe(store, job: str, now: float,
          since: float = 0.0) -> tuple[list[sqlite3.Row], dict[int, sqlite3.Row]]:
    """The looks that can be told of now, and the tasks of which they tell, as `_about` gives them.
    There is no task where nothing is to be told. What an agent wrote in a chat with the person goes
    first and by itself: in a list with others it would stand without its words. A look that was
    given up has nothing to tell: the replies that it wrote before have rows of their own, and what
    else its tasks have is from before it. What ended before `since` is left out."""
    looks = [look for look in store._all(
        "SELECT * FROM looks WHERE job = ? AND ended > ? AND how = 'stored' ORDER BY id",
        (job, max(now - KEPT, since))) if _goes(look, now)]
    about = _about(store, job, looks)
    chat = {number: look for number, look in about.items() if look["why"] == "chat"}
    if chat:
        return [look for look in looks if look["why"] == "chat"], chat
    # Without a try it is the row of a reply whose look goes on (`Looks.ahead`).
    if about and all(look["tries"] for look in about.values()) \
            and now - min(look["ended"] for look in about.values()) < TOGETHER and store._one(
                "SELECT 1 FROM looks WHERE job = ? AND ended IS NULL", (job,)) is not None:
        return [], {}
    return looks, about


def _news(store, job: str, now: float) -> dict | None:
    """The message about what the looks of the agent have stored."""
    looks, about = _ripe(store, job, now)
    if not about:
        return None
    tasks = [for_a_messenger(store, job, store.tasks.task(job, number))
             for number in sorted(about)]
    ended, last = _last(store, job, looks, now)
    turns = [task["came"]["turn"] for task in tasks if task["came"]]
    return {"looks": sorted({*(look["id"] for look in about.values()), *ended}),
            **({"turns": turns} if turns else {}),
            **message(store.job(job), tasks, clock.of(store, job), now, last)}


# What is wrong

def _wrong(store, job: str, now: float) -> dict | None:
    return _nothing_written(store, job, now) or _nothing_read(store, job, now) \
        if _is_there(store, job, now) else None


def _is_there(store, job: str, now: float) -> bool:
    """Whether the person has been at work for as long as a fault has to last: their screen was
    recorded so long, with one or two recordings less at the most, of which the last one can still
    be on its way. Whoever closes the browser and leaves is not told in the evening that nothing is
    read, and not in the morning before they opened it again."""
    [periods] = store._one(
        "SELECT COUNT(DISTINCT start / ?) FROM segments WHERE job = ? AND track = ? AND start > ?",
        (ring.PERIOD, job, ring.VIDEO, int(now) - SILENT - 2 * ring.PERIOD))
    return periods * ring.PERIOD >= SILENT


def _nothing_written(store, job: str, now: float) -> dict | None:
    """The message that the last looks of the agent stored nothing, where there were `IN_A_ROW` or
    more and no message told of one of them. They begin after the last one that stored something,
    also where that was given up in the end. What an agent wrote in a chat says nothing of the
    looks."""
    looks = store._all(
        "SELECT * FROM looks WHERE job = ?1 AND how = 'given_up' AND ended > COALESCE("
        "(SELECT MAX(ended) FROM looks WHERE job = ?1 AND why != 'chat' "
        "AND (how = 'stored' OR id IN (SELECT look FROM drafts))), 0) ORDER BY ended, id", (job,))
    if len(looks) < IN_A_ROW or now - looks[-1]["ended"] > KEPT \
            or not all(_goes(look, now) for look in looks):
        return None
    count = len({number for look in looks for number in json.loads(look["tasks"])})
    messages = (f"{_COUNTS[count - 1] if count <= len(_COUNTS) else count} "
                f"message{'s' if count > 1 else ''}")
    since = _when(looks[0]["asked_at"], clock.of(store, job), now)
    return {"looks": [look["id"] for look in looks], "exact": [],
            "text": f"{job}: your agent has written nothing for {messages} since {since}. "
                    '"jobos hermes status" says what is known.'}


def _nothing_read(store, job: str, now: float) -> dict | None:
    """The message about what `unread` finds, once for each fault."""
    found = unread(store, job, now)
    told = store._one("SELECT value FROM meta WHERE key = ?", (f"looks_fault:{job}",))
    if found is None or told is not None and int(told["value"]) == found[0]:
        return None
    return {"looks": [], "exact": [], "fault": found[0], "text": f"{job}: {found[1]}"}


def unread(store, job: str, now: float) -> tuple[int, str] | None:
    """That no reader of the job has read anything for `SILENT` seconds, where one still tries and
    fails: the fault, and in words why and what helps. The fault is named by the second in which a
    reader last read something, 0 where none ever did, so it is the same one until one reads
    again."""
    readers = store.tasks.reader(job)
    failing = [reader for reader in readers
               if reader["failed"] >= FAILING and now - reader["last"] < TRIES]
    good = max((reader["good"] for reader in readers if reader["good"] is not None), default=None)
    if not failing:
        return None
    began = good if good is not None else store._one(
        "SELECT MAX(at) FROM reader_events WHERE job = ? AND kind = 'failing'", (job,))[0]
    if now - (began or 0) < SILENT:
        return None
    last = max(failing, key=lambda reader: reader["last"])
    why, helps = _FAULTS.get(last["error"], ("the reader of your chats does not work", _MORE))
    since = "yet" if good is None else f"since {_when(good, clock.of(store, job), now)}"
    return int(good or 0), f"{why}, so no message has been read {since}.\n{helps}"


# JobOS's bot

def for_the_bot(store, job: str, now: float, since: float) -> dict | None:
    """What JobOS's bot tells the person now, chosen as `due` chooses it, or None: `tasks`, the
    numbers of those that it is about, and in `last` a sentence where this was the last look of the
    day, or instead of both `text`, what is wrong or what has waited for a day. What was ready
    before `since`, when the bot was connected, is not told.

    None where the bot is not the place for it (`Looks.bot_tells`). Like `for_the_icon` it names a
    task once, and once more after a day (`jobos.server.once_more`), and notes that itself."""
    from jobos.server import once_more      # which makes its message with what stands here

    if not store.looks.bot_tells(job):
        return None
    with store.transaction() as db:
        looks, about = _ripe(store, job, now, since)
        if about:
            ended, last = _last(store, job, looks, now)
            told = {"tasks": sorted(about), "last": _last_look(last)}
            looks = {*(look["id"] for look in about.values()), *ended}
        else:
            wrong = _wrong(store, job, now)
            if wrong is None:
                again = once_more.due(store, job, now, since)
                if again is None:
                    return None
                once_more.note(db, job, again["again"], now)
                return {"text": again["text"]}
            told, looks = {"text": wrong["text"]}, wrong["looks"]
            if "fault" in wrong:
                db.execute("INSERT OR REPLACE INTO meta (key, value) VALUES (?, ?)",
                           (f"looks_fault:{job}", json.dumps(wrong["fault"])))
        db.executemany("UPDATE looks SET told = 'bot', told_at = ?, tells = tells + 1 "
                       "WHERE id = ?", [(now, look) for look in looks])
    return told


# The icon

def for_the_icon(store, job: str, now: float) -> dict:
    """What JobOS's icon shows on the computer that reads the chats, which comes to it with the plan
    of the reader: `front`, how many tasks are the person's to do, and `say`, the numbers of those
    of which a notice says that a reply is ready.

    Where no agent asks for work, nobody but the person is at the new tasks, and they count too.
    `say` is empty where an agent sends messages for the job. Where the agent that works the tasks
    asks something, `asks` has the numbers of those tasks. Like `due` it names a task once, and once
    more after a day (`jobos.server.once_more`), and it notes that itself."""
    from jobos.server import once_more      # which makes its message with what stands here

    today = store.looks.today(job, now)
    alone = today["asked_at"] is None or now - today["asked_at"] > store.looks.numbers.asked
    front = sum(task["who"] == "you" or alone and task["who"] == "nobody"
                for task in store.tasks.tasks(job, "open"))
    if today["tells"]:
        return {"front": front, "say": []}
    with store.transaction() as db:
        ready = {task["id"] for task in store.tasks.tasks(job, "ready")}
        say = {number: look["id"] for number, look in _ripe(store, job, now)[1].items()
               if number in ready}
        db.executemany("UPDATE looks SET told = 'here', told_at = ?, tells = tells + 1 "
                       "WHERE id = ?", [(now, look) for look in set(say.values())])
        # The notice speaks of a reply, so a question of the agent is none for it.
        again = [one for one in once_more.waits(store, job, now) if one["what"] == "reply"]
        once_more.note(db, job, again, now)
        asks = telling_work.for_the_icon(store, db, job, now)
    return {"front": front, "say": sorted({*say, *(one["task"] for one in again)}),
            **({"asks": asks} if asks else {})}
