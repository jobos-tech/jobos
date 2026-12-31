"""What the days of a job went to, in the tools: `tell` says which pieces of work the recorded time
went to, and what of it has no name yet, and `name` gives that its names.

The server cuts the recorded time into stretches and counts them. Every length and every time that
is told here comes from what it counted, and an agent is asked to work out none.

The `list` of an answer is for the person. It is what `jobos server work` prints, without the line
about the clock, which every answer has by itself. This directory cannot import the code of that
command where Hermes has it (`jobos.server.work_cli`), so this is a copy of it as far as the tools
need it, and a test holds the two to each other. A stretch that the agent can name stands under
`without_a_name` with what was on its screens, and not in the list as well.

An agent calls a stretch by the time at which it begins, and what that stands for is kept here
(`LISTED`): it gives a name to the time that it was shown and says no length and no end. Who may
name what, and what is no title, only the server decides (`jobos.server.work_names`). Its
sentences go to the agent as they are.

A title, a sentence and the name of a computer can be anybody's words. Each stands on one line here,
with nothing in it that drives a terminal or has Hermes attach a file (`marks`), because the agent
hands the list on as it is.
"""

from __future__ import annotations

import contextlib
import functools
import json
import re
import threading
import unicodedata
from dataclasses import dataclass
from datetime import date
from typing import Callable, Iterable, Iterator

from . import marks, tools, words
from .clock import Clock
from .tools import Failed, No, Server, answering, dated

MOST = 17_000
"""How many characters the answer for a day has at the most, as it is given out."""

AROUND = 400
"""How many of them are kept for what every answer has: the date, the clock and the job."""

LIST, BESIDE = 12_000, 3_000
"""How many characters `list` has at the most, and how many where stretches are to be named, whose
words need the room."""

KNOWN = 3_500
"""How many characters the pieces have together with which a day can go on."""

NOTE = 1_000
"""How many characters a note has at the most."""

WORDS = 11_000
"""How many characters of what stood on the screens the server is asked for. That is about the room
that is left for them in the answer for a full day."""

TIMES = 3
"""How many times of one kind a note tells. It counts the others."""

STILL, SHORT, DAYS, MOST_DAYS = 10, 5, 7, 31
"""From how many minutes on nothing has to happen on a screen for the time not to count, how many a
stretch has at the least, how many days have a column each in the table of several, and how many of
a piece of work the server gives. The numbers are those of `jobos.server.work_cut`, of the command
and of `jobos.server.work`."""

TITLE = 32
"""How wide the column of the titles is at the least."""

BELOW = " " * 6
"""What stands before a line that belongs to the piece of work above it."""

WHY = {"untouched": ("Not counted: ", ", nobody touched the computer"),
       "still": ("Not counted: ", ", nothing changed on the screen"),
       "not_recorded": ("Not recorded: ", ""), "deleted": ("Deleted: ", "")}
"""What stands before the times that do not count and after them, by the reason (`_reasons`)."""

GAPS = {"untouched": "nobody touched the computer", "still": "nothing changed on the screen",
        "not_recorded": "not recorded", "deleted": "deleted"}
"""The same behind such a time within a stretch."""

SUMS = {"work": "Work", "no_work": "No work", "unnamed": "Without a name", "out": "In no piece"}
"""What the time of a day can be, by the server's word for it."""

LEFT_OUT = "something that is not recorded could be seen"
"""What stands for time in which the recorder left something out at the person's word, as the server
says it (`jobos.server.digest`)."""

COMING = "What is recorded now shows here within about ten minutes."
"""What is said of days of which nothing has arrived yet while a computer records, as the server
says it (`jobos.server.digest`)."""

NOT_SAID = "(the daily pass did not say what this was)"

HOW = (
    "Give each stretch that you can tell to a piece of work, all of them in one call of "
    "jobos_name_work. Look first whether it goes on with one of `pieces`: the same purpose is the "
    "same piece, also in another program and with other words, and what the person corrected there "
    "shows what belongs to it and what does not. Begin a new piece only where none fits. Its title "
    "is two to eight words for what was worked on and not for the program, such as `Booking rules "
    "for returns`: no person's name, no time, no period at the end, in the language of the titles "
    "that are there. Put short things of one kind into one piece, such as mail and small requests. "
    "The sentence says what was done of it on this day and where it stood at the end, from what "
    "stood on the screens and nothing else, without a time or a length. Leave out what was "
    "private, what has neither words nor the title of a window, and what these do not explain: it "
    "stays without a name, and that is right.")
"""How an agent names the stretches of a day. It stands beside them in full, so that a chat that
names nothing does not carry it. What it asks for stands in the description of `jobos_name_work` in
short as well: a model does that more often than what an answer asks for."""

NONE_YET = "None yet: every piece of this job is a new one."
"""What stands in the place of the pieces on the first evening."""

SWITCHED_OFF = ("The daily pass does not name the work of this job, because the person has not "
                "turned that on.")
"""What the pass is told while that is so, and nothing else. What it does then is said in its
skill."""

OLDER = ("This JobOS server does not know pieces of work yet. `jobos update` on its computer "
         "brings it up to date.")

MORE = re.compile(r"  (\d+) more rows?")
"""The row with which the server counts those that it left out of a stretch."""

TIME = re.compile(r"\d\d:\d\d( [+-]\d\d:\d\d(:\d\d)?)?")
"""How a stretch is called: by the time at which it begins, with the offset behind one that comes
twice. The reason of a refusal repeats nothing else of an entry, because a model can put there what
stood on a screen, and that must not come back in a sentence of the tool."""

NUMBER = re.compile(r"(\d{1,15})(\.0)?")
"""The number of a piece of work as a model gives it, also as a text."""

NOT_READ = ("Nothing was written, because something in this call has the wrong form. Put it right "
            "and send the whole call again.")

REFUSED, REPEATED = 10, 80
"""How many refusals an answer has at the most, and how many characters one of them repeats of an
argument. Of what is left out it says how much that is."""

MIDWAY = ("What stands in `done` went through before this. jobos_work shows what is there now, and "
          "whether the rest went through as well.")
"""What stands beside a call that failed after it had begun to change something."""

RULES = ("persons", "naming_off", "unattended")
"""The server's words for what it lets this agent not do. It answers these with the status that a
wrong token has too, and has done its work all the same: an agent counts a failure against all of
the tools together."""


@dataclass(frozen=True)
class Listing:
    """The stretches of a day as a chat was given them, each called by the time at which it begins:
    `times` has the parts of every one as the server takes them, `bare` names those that this agent
    can give a name, and `shown` has the parts of those that it was given with their words."""

    day: str
    times: dict[str, list[list]]
    bare: list[str]
    shown: dict[str, list[list]]


LISTED: dict[tuple[str, str, str], Listing] = {}
"""What was given out of a day last, the newest at the end: by the chat, the job and the day. The
server can cut the day another way by the time that the names come, because more of it was recorded
or read, and a name is for the time that the agent was shown."""

MOST_LISTED = 50
"""How many days are kept."""

LISTING = threading.Lock()
"""Held while an entry of `LISTED` is made. Calls can run beside each other."""


@answering
def tell(settings: dict, args: dict) -> dict:
    """`jobos_work`."""
    return dated(functools.partial(_told, settings))(settings, args)


def _told(settings: dict, server: Server, clock: Clock, args: dict) -> dict:
    told, piece = {"job": server.job}, str(args.get("piece") or "").strip()
    with _older_told():
        if settings.get("writer") == "pass" and not _names_work(server):
            return told | {"note": SWITCHED_OFF}
        if piece:
            return told | _of_a_piece(server, clock, piece)
        first, last, *_ = _days_in(args, clock)
        if first != last:
            return told | _of_days(server, first, last)
        return told | _of_a_day(settings, server, clock, last)


@contextlib.contextmanager
def _older_told():
    """Say of a server that has no such address that it is older than pieces of work."""
    try:
        yield
    except No as no:
        if no.more.get("code") != "not_found":
            raise
        raise No(OLDER) from None


def _names_work(server: Server) -> bool:
    """Whether the person has the daily pass name the work of this job."""
    switches = json.loads(server.about_job("settings")).get("switches", ())
    return next((one["on"] for one in switches if one["name"] == "name_work"), True)


# A day

def _of_a_day(settings: dict, server: Server, clock: Clock, day: date) -> dict:
    """What a day went to. Who may name nothing, as a scheduled run that is not the daily pass, is
    given the list alone, and the pass is not given again what it has left out before."""
    writer = settings.get("writer", "unattended")
    found = json.loads(server.about_job(
        "work", day=day.isoformat(), words=None if writer == "unattended" else WORDS))
    told = {"day": found["day"]}
    if not any(found["sums"].values()):
        return told | ({"open": found["open"]} if found["open"] else {}) | {"note": _nothing(found)}
    to_name, say = _to_name(found, writer), _say(server, clock, found)
    note = _note(found, say)
    told["list"] = _fitting(_day(server.job, found, say, to_name), BESIDE if to_name else LIST,
                            "(no room here for {} more of this day)")
    shown: list[dict] = []
    if to_name:
        told |= {"without_a_name": "", "pieces": _fitting(
                    [_known(one) for one in found["known"]], KNOWN,
                    "(no room here for {} more: `piece` of jobos_work finds one by its title)")
                 or NONE_YET, "how": HOW}
        told["without_a_name"], fit = _without_a_name(
            to_name, found["small"], say, MOST - AROUND - _size(told | {"open": found["open"],
                                                                      "note": note}))
        # Of a stretch without words nobody could say what it was, unless the server says that it
        # can be told by the titles of its windows. Without that it can still get some words.
        shown = [one for one in to_name[:fit]
                 if one["words"] in ("read", "in_part") or one.get("titled")]
    _keep(settings, server.job, _listing(found, clock, to_name, shown))
    if to_name or found["open"]:
        told["open"] = found["open"]
    return told | {"note": note}


def _to_name(found: dict, writer: str) -> list[dict]:
    """The stretches of a day that this writer can give a name."""
    return [one for one in found["unnamed"]
            if writer != "unattended" and not (writer == "pass" and one["left"])]


def _nothing(found: dict) -> str:
    """What is said of a day that has no time."""
    computers = found["reading"]["computers"]
    # An older server does not say what is recorded now.
    coming = any(computer.get("coming") for computer in computers)
    if any(computer["deleted"] for computer in computers):
        said = f"Nothing is left of {found['day']}: what was recorded was deleted."
    elif coming:
        said = f"Nothing of {found['day']} is here yet."
    else:
        so_far = " so far" if found["until"] < found["to"] else ""
        said = f"Nothing was recorded on {found['day']}{so_far}."
    return f"{said} {COMING}" if coming else said


@dataclass(frozen=True)
class _Say:
    """How the times of an answer and its stretches are written."""

    clock: Clock
    names: dict[str, str]       # what the computer of each pairing is called
    waits: frozenset[str]       # the pairings of which more words will be read

    def at(self, moment: int) -> str:
        """The time of the day at a moment, by which a stretch that begins then is called."""
        return self.clock.written(moment, "%H:%M")

    def span(self, begins: int, ends: int) -> str:
        return f"{self.at(begins)} to {self.at(ends)}"

    def time(self, one: dict) -> str:
        """From when to when a stretch goes, with its length where that is another one."""
        span, about = self.span(one["from"], one["to"]), _about(one)
        if not about and 60 * one["minutes"] == one["to"] - one["from"]:
            return span
        return f"{span} ({about}{_length(one['minutes'])})"

    def computers(self, stretches: list[dict], one: dict) -> list[str]:
        """The names of the computers that speak for one of these stretches, as a column that is
        there only where several speak for them."""
        if len({client for each in stretches for client in each["clients"]}) < 2:
            return []
        return [", ".join(self.names.get(client, client) for client in one["clients"])]

    def what(self, one: dict) -> str:
        """What stands for a stretch that is in no piece of work, or why nothing does."""
        if one["meeting"] is not None:
            what = (f"a meeting: {_line(one['head'])}" if one["head"] else
                    f"a meeting, {one['meeting']}")
        elif one["head"]:
            what = _line(one["head"])
        elif one.get("left_out"):
            what = LEFT_OUT
        else:
            yet = " yet" if self.waits.intersection(one["clients"]) else ""
            what = {"unread": f"recorded, not read{yet}",
                    "failed": "could not be read"}.get(one["words"], "no words on the screen")
        return f"{what} {NOT_SAID}" if one.get("left") else what


def _say(server: Server, clock: Clock, found: dict) -> _Say:
    """How a day is written. Where something of it is not read, the server is asked whether it still
    will be: it reads no recording by itself that is some days old."""
    known, waits = server.clients(ended=True), frozenset()
    unread = [one for one in (*found["unnamed"], *found["out"]) if _unread(one)]
    if unread and found["reading"]["sentence"] is None:
        far = json.loads(server.about_job("text", start=min(one["from"] for one in unread),
                                          end=max(one["to"] for one in unread)))
        waiting = {one["client"] for one in far["computers"] if one["waiting"]}
        waits = frozenset(client["id"] for client in known
                          if client.get("computer", client["id"]) in waiting)
    called = words._called(server, known)
    return _Say(clock, {client: _line(name) for client, name in called.items()}, waits)


def _unread(one: dict) -> bool:
    return one["meeting"] is None and one["words"] == "unread"


def _about(one: dict) -> str:
    """The times of a meeting are not exact where nobody knows when it began or ended."""
    return "about " if one.get("about") else ""


def _day(job: str, found: dict, say: _Say, apart: list[dict]) -> list[str]:
    """The list of a day in its entries, each of one or more lines. Stretches that stand `apart` are
    not in it, but their time is in its sums."""
    sums = found["sums"]
    pieces = sorted(found["pieces"], key=lambda one: -one["minutes"])
    counting = [one for one in pieces if one["counts"]]
    if counting or not sums["unnamed"]:
        within = f" in {_counted(len(counting), 'piece')}" if counting else ""
        begins = f"{_length(sums['work'])} of work{within}."
    else:
        begins = f"{_length(sums['unnamed'])} without a name."
    said = [f"{_named(found['day'])}, {job}: {begins}\n"]
    unnamed = [one for one in found["unnamed"] if one not in apart]
    lists = {"unnamed": _listed(unnamed, say), "out": _listed(found["out"], say)}
    if found["small"] and not apart:
        lists["unnamed"].append(f"  {_small(found['small'])}")
    if sums["unnamed"] == sum(sums.values()):       # which the first line has said
        if lists["unnamed"]:
            said += [*lists["unnamed"], ""]
        if not any(one["left"] for one in found["unnamed"]):
            said.append("Nobody has named this day yet.")
    else:
        said += _pieces(counting, say)
        if counting:
            said[-1] += "\n"
        for name in ("no_work", "unnamed", "out"):
            if sums[name]:
                said.append(f"{SUMS[name]}: {_length(sums[name])}")
            if name == "no_work":
                said += _pieces([one for one in pieces if not one["counts"]], say)
            said += [BELOW + line.strip() for line in lists.get(name, ())]
    unchecked = [say.span(one["from"], one["to"]) for one in _unchecked(found)]
    if unchecked:
        said.append(f"Counts whole, because not all of its words are read: {', '.join(unchecked)}")
    aside = sorted([*_reasons(found, "aside"),
                    *(gap for one in _stretches(found) for gap in _reasons(one, "gaps"))])
    for why, (before, after) in WHY.items():
        spans = [say.span(begins, ends) for begins, ends, its in aside if its == why]
        if spans:
            said.append(before + ", ".join(spans) + after)
    return said


def _reasons(holder: dict, name: str) -> list[list]:
    """What does not count by the list `name` of a stretch or a day, each as `[from, to, why]`. Of
    the time in which nothing happened the server says beside that list where nobody touched the
    computer, and one from before does not."""
    untouched = holder.get("untouched") or ()
    return [[begins, ends, "untouched" if [begins, ends] in untouched else why]
            for begins, ends, why, *_ in holder[name]]


def _stretches(found: dict) -> list[dict]:
    """Every stretch of a day, with a name or without."""
    return [*found["unnamed"], *found["out"],
            *(stretch for one in found["pieces"] for stretch in one["stretches"])]


def _pieces(pieces: list[dict], say: _Say) -> list[str]:
    """The pieces of work of a day, each with its times and what was done."""
    titles = [_line(one["title"]) for one in pieces]
    wide, said = max([TITLE, *map(len, titles)]), []
    for one, title in zip(pieces, titles):
        since = f"goes on from {_named(one['before'])}" if one["before"] else "new"
        said.append("\n".join([
            f"{one['id']:4}  {title:{wide}}  {_length(one['minutes']):>10}   {since}",
            BELOW + ", ".join(map(say.time, one["stretches"])), *_sentences(one["sentences"])]))
    return said


def _sentences(sentences: list[dict]) -> list[str]:
    return [BELOW + _line(one["text"]) for one in sentences]


def _listed(stretches: list[dict], say: _Say) -> list[str]:
    """A line for each of these stretches that are in no piece of work, in columns."""
    rows = [(say.time(one), *say.computers(stretches, one), say.what(one)) for one in stretches]
    wide = [max(map(len, column)) for column in zip(*rows)]
    return ["  " + "  ".join(f"{text:{width}}" for text, width in zip(row, wide)).rstrip()
            for row in rows]


def _small(small: list[list]) -> str:
    """What is too short for a stretch, in one line."""
    minutes = sum(ends - begins for begins, ends, *_ in small) // 60
    return f"{_length(minutes)} in {_counted(len(small), 'place')} of less than {SHORT} minutes"


def _unchecked(found: dict) -> list[dict]:
    """The stretches of which nobody can say whether the screen stood still in them. Where the log
    of the windows shows that it did not, the server has them `checked`."""
    return [one for one in found["unnamed"] if one["meeting"] is None
            and one["words"] in ("in_part", "unread", "failed") and not one.get("checked")
            and one["minutes"] >= STILL]


# What an agent names a day by

def _without_a_name(stretches: list[dict], small: list[list], say: _Say,
                    room: int) -> tuple[str, int]:
    """The stretches that are to be named, each with what stood on its screens, in `room`
    characters, and how many of them have room.

    Where that is too little the stretches that have the most rows lose some, and each says how
    many. Only where one row for each is still too much are the last stretches left out, and
    counted."""
    parts = []
    for one in stretches:
        gaps = "".join(f", without {say.span(begins, ends)}, {GAPS[why]}"
                       for begins, ends, why in _reasons(one, "gaps"))
        beside = say.computers(stretches, one)
        if one["meeting"] is not None or not one["rows"]:
            beside.append(say.what(one))
        elif one["left"]:
            beside.append(NOT_SAID)
        parts.append(["  ".join([f"{say.span(one['from'], one['to'])}  {_about(one)}"
                                 f"{_length(one['minutes'])}{gaps}", *beside]),
                      *(_escaped(" ".join(row.splitlines())) for row in one["rows"])])
    if small:
        parts.append([_small(small)])
    sizes = [_size("\n".join(part)) for part in parts]
    while sum(sizes) > room and (longer := [place for place, part in enumerate(parts)
                                            if _can_lose(part)]):
        most = max(longer, key=sizes.__getitem__)
        parts[most] = _shorter(parts[most])
        sizes[most] = _size("\n".join(parts[most]))
    return _as_many(["\n".join(part) for part in parts], room,
                    "(no room here for {} more of the stretches)")


def _can_lose(part: list[str]) -> bool:
    """Whether a stretch has more than one row beside the one that counts those it has lost."""
    return len(part) > (3 if MORE.fullmatch(part[-1]) else 2)


def _shorter(part: list[str]) -> list[str]:
    """A stretch without the row in its middle. The first rows are the titles that stood there the
    longest, and the last ones what came last, by which an agent says where the work stood. The row
    that counts those left out stays the last one: without it a stretch would seem to be whole."""
    counted = MORE.fullmatch(part[-1])
    left_out = int(counted[1]) if counted else 0
    rows = part[:-1] if counted else part
    middle = max(2, len(rows) // 2)
    return [*rows[:middle], *rows[middle + 1:],
            f"  {left_out + 1} more row{'s' if left_out else ''}"]


def _known(one: dict) -> str:
    """A piece of work with which a day can go on, and what the person corrected about it."""
    said = [f"{one['id']}  {_line(one['title'])}",
            f"last on {one['last']}, {_length(one['minutes'])} in all"]
    for begins, those in (("the person joined to it", one["joined"]),
                          ("the person took out of it", one["out"])):
        if those:
            others = f" and {len(those) - TIMES} more" if len(those) > TIMES else ""
            said.append(f"{begins}: {', '.join(map(_line, those[:TIMES]))}{others}")
    if one["was"]:
        said.append(f"an agent called it: {_line(one['was'])}")
    if not one["counts"]:
        said.append("no work, as the person said")
    return "; ".join(said)


def _note(found: dict, say: _Say) -> str | None:
    """What the answer for a day cannot know: a remark on each line, and None where there is
    nothing to say."""
    unread = [one for one in found["unnamed"] if _unread(one)]
    sentence, said = found["reading"]["sentence"], []
    if sentence is None:
        waits = [one for one in unread if say.waits.intersection(one["clients"])]
        if waits:
            said.append(f"The words {_when(waits, say)} are not read yet. They come once their "
                        "recording is read.")
        if len(waits) < len(unread):
            never = [one for one in unread if one not in waits]
            said.append(f"The words {_when(never, say)} are not read, and JobOS does not read them "
                        "by itself any more.")
    elif unread or any(one["meeting"] is None and one["words"] == "in_part"
                       for one in found["unnamed"]):
        why = words._cut(" ".join(sentence.split()), words.SENTENCE).removesuffix(".")
        bare = ("neither words nor the title of a window"
                if any(one.get("titled") for one in unread) else "no words")
        said.append(f"The words of the screens are not read: {why}. What has {bare} cannot be "
                    "named from here, but a meeting that has a record can.")
    if unchecked := _unchecked(found):
        when = _when(unchecked, say)
        said.append(f"{when[0].upper()}{when[1:]} nobody can say whether the screen stood still, "
                    "so all of it counts.")
    return _fitting(said, NOTE, "There is no room here for {} more.") or None


def _when(stretches: list[dict], say: _Say) -> str:
    """The times of these stretches, those as one that follow each other."""
    spans = _joined([one["from"], one["to"]] for one in stretches)
    told = [f"from {say.span(*span)}" for span in spans[:TIMES]]
    if len(spans) > TIMES:
        others = len(spans) - TIMES
        told.append(f"at {others} other time{'' if others == 1 else 's'}")
    return _and(told)


def _joined(spans: Iterable[list[int]]) -> list[list[int]]:
    """These times in their order, those as one that touch or overlap each other."""
    joined: list[list[int]] = []
    for begins, ends in sorted(spans):
        if joined and begins <= joined[-1][1]:
            joined[-1][1] = max(joined[-1][1], ends)
        else:
            joined.append([begins, ends])
    return joined


# Several days

def _of_days(server: Server, first: date, last: date) -> dict:
    """The hours of several days as a table, and below it each day with its pieces of work."""
    found = json.loads(server.about_job("work/hours", **{"from": first.isoformat(),
                                                         "to": last.isoformat()}))
    told = {"from_day": first.isoformat(), "to_day": last.isoformat()}
    if not any(sum(found[name]) for name in SUMS):
        return told | {"note": f"Nothing from {first} to {last} is here yet. {COMING}"
                       if found.get("coming") else f"Nothing was recorded from {first} to {last}."}
    days = [f"\n{said}" for number in range(len(found["days"])) if (said := _one_of(found, number))]
    return told | {"list": _fitting([_table(found), *days], LIST,
                                    "\n(no room here for {} more of these days: ask for fewer)"),
                   "note": None}


def _table(found: dict) -> str:
    """The hours of some days: a row for each piece of work, and one for each of the sums. More than
    `DAYS` days are told by weeks."""
    days = [date.fromisoformat(day) for day in found["days"]]
    said = []
    if len(days) > DAYS:
        said.append("By weeks from Monday on, each under its first day.")
        starts = [number for number, day in enumerate(days) if not number or not day.weekday()]
        columns = {f"{days[begins].day} {days[begins]:%b}": range(begins, ends)
                   for begins, ends in zip(starts, [*starts[1:], len(days)])}
    else:
        columns = {f"{day:%a} {day.day}": [number] for number, day in enumerate(days)
                   if day.weekday() < 5 or any(found[name][number] for name in SUMS)}

    def row(number: str, title: str, minutes: list[int]) -> list[str]:
        times = [*(sum(minutes[one] for one in column) for column in columns.values()),
                 sum(minutes)]
        return [number, title, *(f"{time // 60}:{time % 60:02}" if time else "-"
                                 for time in times)]

    rows = [["", "", *columns, "Sum"],
            *(row(str(one["id"]), _line(one["title"]), one["minutes"])
              for one in found["pieces"] if one["counts"]),
            *(row("", said_of, found[name]) for name, said_of in SUMS.items()
              if name == "work" or any(found[name]))]
    wide = [max(2, *map(len, column)) for column in zip(*rows)]
    return "\n".join([*said, *("  " + "  ".join([
        f"{number:>{wide[0]}}", f"{title:{wide[1]}}",
        *(f"{time:>{width}}" for time, width in zip(times, wide[2:]))])
        for number, title, *times in rows)])


def _one_of(found: dict, number: int) -> str:
    """One of several days: its sums, and its pieces of work with what was done of each. Empty for
    a day without time."""
    sums = [f"{SUMS[name].lower()} {_length(found[name][number])}" for name in SUMS
            if found[name][number]]
    if not sums:
        return ""
    said = [f"{_named(found['days'][number])}: {', '.join(sums)}"]
    for one in sorted(found["pieces"], key=lambda one: -one["minutes"][number]):
        if minutes := one["minutes"][number]:
            said += [f"{one['id']:4}  {_line(one['title'])}, {_length(minutes)}"
                     f"{'' if one['counts'] else ', no work'}",
                     *_sentences(one["sentences"][number])]
    return "\n".join(said)


# A piece of work

def _of_a_piece(server: Server, clock: Clock, of: str) -> dict:
    """One piece of work with its days, by its number or by words, and where the person left it."""
    try:
        found = json.loads(server.about_job("work/piece", of=of))
    except No as no:
        if no.more.get("code") != "no_piece":
            raise
        raise No(f"This job has no piece of work {of}. Words of its title find it as well.",
                 code="no_piece") from None
    piece, stopped = found["piece"], found["stopped"]
    if piece is None and not found["others"]:
        return {"note": "No piece of work has these words in its title or in a sentence."}
    if piece is None:
        titles = [_line(one["title"]) for one in found["others"]]
        wide = max(map(len, titles))
        return {"list": "\n".join(["Several pieces of work fit. Ask for one by its number:", *(
            f"{one['id']:4}  {title:{wide}}  last on {_named(one['last'])}"
            for one, title in zip(found["others"], titles))]), "note": None}
    say = _Say(clock, {}, frozenset())
    day = clock.date(stopped["at"]).isoformat()
    left = {"day": day, "from": tools._local(stopped["from"], clock),
            "to": tools._local(stopped["to"], clock), "film": stopped["film"]}
    if stopped["film"] == "kept":
        left["at"] = tools._local(stopped["at"], clock)
        known = server.clients(ended=True)
        if words._several(known):
            left["computer"] = words._called(server, known).get(stopped["client"],
                                                                stopped["client"])
    return {"list": _fitting(_piece(piece, stopped, day, say), LIST,
                             "(no room here for {} more of its days)"),
            "stopped": left, "note": None}


def _piece(piece: dict, stopped: dict, day: str, say: _Say) -> list[str]:
    """A piece of work in its entries: where the person stopped, and then each of its days."""
    more = " or more" if len(piece["days"]) == MOST_DAYS else ""
    said = [f"{piece['id']}  {_line(piece['title'])}: {_length(piece['minutes'])} on "
            f"{_counted(len(piece['days']), 'day')}{more}{'' if piece['counts'] else ', no work'}."]
    if piece["joined"]:
        said.append("Joined to it: " + ", ".join(f"{one['id']} {_line(one['title'])}"
                                                 for one in piece["joined"]))
    said += ["", f"You stopped on {_named(day)} at {say.at(stopped['to'])}, after "
                 f"{_length(stopped['minutes'])}:"]
    if stopped["sentence"]:
        said.append(BELOW + _line(stopped["sentence"]))
    if stopped["head"]:
        said.append(f"{BELOW}On the screen then: {_line(stopped['head'])}")
    if stopped["film"] != "kept":
        said.append(f"{BELOW}The picture of that moment is no longer kept.")
    return ["\n".join(said) + "\n", *("\n".join([
        f"  {_named(one['day']):20}   {_length(one['minutes']):>10}   "
        + ", ".join(map(say.time, one["stretches"])), *_sentences(one["sentences"])])
        for one in piece["days"])]


# The names

@answering
def name(settings: dict, args: dict) -> dict:
    """`jobos_name_work`. What cannot be done of one entry refuses that one and costs the others
    nothing. A call in which something has the wrong form is refused as a whole."""
    return dated(functools.partial(_name, settings))(settings, args)


def _name(settings: dict, server: Server, clock: Clock, args: dict) -> dict:
    writer = settings.get("writer", "unattended")
    entries, corrections = _read(args)
    day = _days_in({"day": args.get("day")}, clock)[1].isoformat()
    with _older_told():
        if writer == "pass" and not _names_work(server):
            return {"job": server.job, "note": SWITCHED_OFF}
        listing = LISTED.get((settings.get("chat"), server.job, day))
        if listing is None:
            # The process was started anew, or nobody says which chat this is: then the day as it is
            # now has to do. The answer has it too, but for a run from which no name is taken.
            found = json.loads(server.about_job("work", handed_on=writer != "unattended", day=day))
            listing = _listing(found, clock, _to_name(found, writer))
        _apart(entries, lambda begins: [
            minute for _, first, until in listing.times.get(begins, ())
            for minute in range(first, until, 60)])
        # Only a pass that gave a list, and be it an empty one, has said what it leaves without a
        # name.
        leaves = writer == "pass" and args.get("work") is not None
        done: list[str] = []
        try:
            return _written_down(settings, server, clock, listing, entries, corrections,
                                 _left(listing, entries) if leaves else [], done)
        except Exception as error:      # also a connection that ended in the middle of the answer
            if isinstance(error, No) and not done:
                raise
            failed = error if isinstance(error, Failed) else Failed(
                f"{type(error).__name__}: {error}")
            failed.more |= {"done": done, "note": MIDWAY}
            raise failed from None


def _written_down(settings: dict, server: Server, clock: Clock, listing: Listing,
                  entries: list[dict], corrections: list[dict], left: list[list],
                  done: list[str]) -> dict:
    """Have the server make these changes. Each that went through is added to `done`, because the
    next one can fail."""
    writer, told, day = settings.get("writer", "unattended"), {"job": server.job}, listing.day
    corrected, wrong = _corrected(server, writer, corrections, done)
    answers, names = {}, {}             # what became of an entry, and what is sent, by its place
    for place, one in enumerate(entries):
        try:
            entry = _entry(one, listing, writer)
            if one.get("out"):
                answers[place] = _taken_out(server, writer, entry)
                done.append(f"{_and(one['stretches'])} taken out of every piece")
            else:
                names[place] = entry
        except No as no:
            answers[place] = {"refused": str(no)}
    # Last and in every case: this answer has the day as it is after all of the changes.
    answer = _sent(server, "names", {"writer": writer, "day": day, "names": list(names.values()),
                                     "left": left})
    for place, one in zip(names, answer["names"]):
        answers[place] = {"refused": one["message"]} if "refused" in one else {
            "piece": one["named"], **({"new": True} if one.get("new") else {})}
        if "refused" not in one:
            done.append(f"{_and(entries[place]['stretches'])} put into piece {one['named']}")
    found = answer["day"]
    now = _listing(found, clock, _to_name(found, writer))
    # What was called by its beginning before still can be, also where it is a part of another
    # stretch by now.
    _keep(settings, server.job, Listing(day, listing.times | now.times, now.bare, listing.shown))
    told |= {"day": day, "named": [answers[place] for place in sorted(answers)
                                   if "refused" not in answers[place]],
             **({"corrected": corrected} if corrected else {}),
             "refused": _first([{"stretches": _repeated(entries[place]["stretches"]),
                                 "why": answers[place]["refused"]}
                                for place in sorted(answers) if "refused" in answers[place]]
                               + wrong)}
    if not any(found["sums"].values()):
        return told | {"list": _nothing(found)}
    return told | {"list": _fitting(_day(server.job, found, _say(server, clock, found), []),
                                    min(LIST, MOST - AROUND - _size(told)),
                                    "(no room here for {} more of this day)")}


def _listing(found: dict, clock: Clock, bare: list[dict], shown: Iterable[dict] = ()) -> Listing:
    """The stretches of a day by the times at which they begin, as the answers write them."""
    def begins(one: dict) -> str:
        return clock.written(one["from"], "%H:%M")

    return Listing(found["day"], {begins(one): one["times"] for one in _stretches(found)},
                   [begins(one) for one in bare], {begins(one): one["times"] for one in shown})


def _keep(settings: dict, job: str, listing: Listing) -> None:
    """Keep what the chat of this call was given. Where Hermes does not say which chat it is nothing
    is kept: what another one was given could be taken for it."""
    if not settings.get("chat"):
        return
    key = (settings["chat"], job, listing.day)
    with LISTING:
        LISTED.pop(key, None)
        LISTED[key] = listing
        while len(LISTED) > MOST_LISTED:
            del LISTED[next(iter(LISTED))]


def _sent(server: Server, what: str, body: dict) -> dict:
    """The server's answer to a change of the names."""
    try:
        return json.loads(server.to_job("work/" + what, body))
    except Failed as failed:
        if failed.more.get("code") not in RULES:
            raise
        raise No(str(failed), **failed.more) from None


def _read(args: dict) -> tuple[list[dict], list[dict]]:
    """The entries of `work` and of `correct` in the form in which the tool goes on with them.

    Where anything has another form the whole call is refused, before the server is asked for
    something. Otherwise the daily pass would leave without a name for good what it has only
    written down wrongly."""
    read, wrong = {}, []
    for name, form in (("work", _to_give), ("correct", _to_correct)):
        given, read[name] = args.get(name), []
        if given is not None and not isinstance(given, list):
            wrong.append(f"`{name}` is a list with an object for each piece of work.")
            continue
        for place, one in enumerate(given or [], 1):
            try:
                read[name].append(form(one if isinstance(one, dict) else {}))
            except No as no:
                wrong.append(f"Entry {place} of `{name}`: {no}")
    if wrong:
        raise No(" ".join([NOT_READ, *_first(wrong)]))
    _apart(read["work"], lambda begins: [begins])
    return read["work"], read["correct"]


def _apart(entries: list[dict], parts: Callable[[str], Iterable]) -> None:
    """Refuse a call in which two entries have the same time: one of them would be done and undone
    by the other, and both told as done. `parts` gives what the stretch that begins at a time
    consists of: its minutes, or that time alone while nothing is known of the day."""
    taken, both = {}, []
    for place, one in enumerate(entries, 1):
        for begins in one["stretches"]:
            others = {taken.setdefault(part, place) for part in parts(begins)} - {place}
            both += [f"Entries {other} and {place} of `work` both have the time from {begins}, and "
                     "a stretch belongs into one of them." for other in sorted(others)]
    if both:
        raise No(" ".join([NOT_READ, *_first(both)]))


def _to_give(one: dict) -> dict:
    """An entry of `work`. What was left empty is left out: a model can fill in every key that the
    tool has. It also gives a single time as a text and not in a list."""
    given = one.get("stretches")
    times = [" ".join(each.split()) if isinstance(each, str) else ""
             for each in ([given] if isinstance(given, str) else given)
             ] if isinstance(given, (str, list)) else []
    if not times or not all(map(TIME.fullmatch, times)):
        raise No("`stretches` is a list of the times at which they begin, such as 09:02.")
    entry = {"piece": _piece_in(one, "piece"), "title": _text_in(one, "title"),
             "sentence": _text_in(one, "sentence"), "out": _yes_in(one, "out")}
    return {"stretches": list(dict.fromkeys(times)),
            **{key: value for key, value in entry.items() if value}}


def _to_correct(one: dict) -> dict:
    """An entry of `correct`."""
    entry = {"piece": _piece_in(one, "piece"), "title": _text_in(one, "title"),
             "into": _piece_in(one, "into"), "no_work": _yes_in(one, "no_work")}
    if not entry["piece"] or not (entry["title"] or entry["into"] or entry["no_work"] is not None):
        raise No("it has `piece`, the number of a piece of work, and what is to change: `title`, "
                 "`into` or `no_work`.")
    return entry


def _piece_in(one: dict, key: str) -> int:
    """The number of a piece of work that an entry has, and 0 where it has none."""
    given = one.get(key)
    text = "" if given is None else str(given).strip()
    if isinstance(given, bool) or text and not NUMBER.fullmatch(text):
        raise No(f"`{key}` is the number of a piece of work.")
    return int(text.partition(".")[0] or 0)


def _text_in(one: dict, key: str) -> str:
    """A text that an entry has, empty where it has none."""
    given = one.get(key)
    if given is not None and not isinstance(given, str):
        raise No(f"`{key}` is a text.")
    return given or ""


def _yes_in(one: dict, key: str) -> bool | None:
    """A yes or no that an entry has, also where it is written as a text, and None where it has
    none. A text that is neither would count as a yes in Python."""
    given = one.get(key)
    if isinstance(given, str):
        given = {"true": True, "false": False}.get(given.strip().lower(), given)
    if given is not None and not isinstance(given, bool):
        raise No(f"`{key}` is true or false.")
    return given


def _entry(one: dict, listing: Listing, writer: str) -> dict:
    """An entry as the server takes it."""
    if unknown := [begins for begins in one["stretches"] if begins not in listing.times]:
        raise No(_no_stretch(unknown, listing, writer))
    return {"times": [part for begins in one["stretches"] for part in listing.times[begins]],
            **{key: one[key] for key in ("piece", "title", "sentence") if key in one}}


def _no_stretch(unknown: list[str], listing: Listing, writer: str) -> str:
    """What is said where no stretch begins at a time, with the times at which one does."""
    said = (f"No stretch of {listing.day} that has no name begins at "
            f"{_and(_repeated(unknown), 'or')}.")
    if listing.bare:
        said += f" Those that do begin at {_and(listing.bare)}."
    others = [one for one in listing.times if one not in listing.bare]
    if others and writer != "pass":
        said += f" Those that have one begin at {_and(others)}."
    return said


def _first(refused: list) -> list:
    """As many of these refusals as an answer has, and how many there are beside them."""
    others = len(refused) - REFUSED
    return [*refused[:REFUSED], f"... and {others} more"] if others > 0 else refused


def _repeated(times: list[str]) -> list[str]:
    """The times that an entry gave, as a refusal repeats them."""
    told = times
    for count in range(min(len(times), REPEATED // len("09:02")), 0, -1):
        told = times[:count] + [f"{len(times) - count} more"] * (count < len(times))
        if len(", ".join(told)) <= REPEATED:
            break
    return told


def _days_in(args: dict, clock: Clock) -> tuple:
    """The days for which the arguments ask, as `tools._days` has them. Its refusal repeats the
    `day`, so one that is too long to be any is cut before."""
    given = args.get("day")
    return tools._days(args | {"day": words._cut(str(given), REPEATED)} if given else args, clock)


def _taken_out(server: Server, writer: str, entry: dict) -> dict:
    """Take the time of an entry out of every piece of work."""
    if len(entry) > 1:
        raise No("Time that belongs to no piece has `out` alone beside its `stretches`.")
    _sent(server, "put", {"writer": writer, "out": True,
                          "times": _joined([begins, ends] for _, begins, ends in entry["times"])})
    return {"out": True}


def _left(listing: Listing, entries: list) -> list[list]:
    """The time that the daily pass was shown and does not name, so that it is not shown it again.
    An entry that is refused names its stretches too: they are put right, or left out then."""
    named = {begins for entry in entries for begins in entry["stretches"]}
    return [part for one, parts in listing.shown.items() if one not in named for part in parts]


def _corrected(server: Server, writer: str, corrections: list[dict],
               done: list[str]) -> tuple[list[int], list[dict]]:
    """Change pieces of work as the person asked for it: the numbers of those that were changed, and
    what was refused."""
    changed, refused = {}, []
    for one in corrections:
        try:
            for what, change, said in _changes(one):
                _sent(server, what, {"writer": writer, **change})
                changed[one["piece"]] = True
                done.append(f"piece {one['piece']} {said}")
        except No as no:
            refused.append({"piece": one["piece"], "why": str(no)})
    return list(changed), refused


def _changes(one: dict) -> Iterator[tuple[str, dict, str]]:
    """The changes for which an entry of `correct` asks, each as the server takes it, and as it is
    said once it is done. A `no_work` that is false says that a piece is work after all, but only
    where it stands alone: beside another change a model has filled in a key that it did not
    need."""
    piece, title, into, no_work = (one[key] for key in ("piece", "title", "into", "no_work"))
    if title:
        yield "set", {"piece": piece, "title": title}, "renamed"
    if into:
        yield "join", {"piece": piece, "into": into}, f"joined to {into}"
    if no_work or no_work is False and not (title or into):
        yield ("set", {"piece": piece, "counts": not no_work},
               f"marked as {'no ' if no_work else ''}work")


# How it is written

def _length(minutes: int) -> str:
    """So many minutes as a person reads them: `45 min`, `1 h 07 min`, `2 h`."""
    hours, rest = divmod(minutes, 60)
    if not hours:
        return f"{rest} min"
    return f"{hours} h {rest:02} min" if rest else f"{hours} h"


def _named(day: str) -> str:
    return f"{date.fromisoformat(day):%A %Y-%m-%d}"


def _counted(count: int, noun: str) -> str:
    return f"{count} {noun}{'' if count == 1 else 's'}"


def _and(words: list[str], last: str = "and") -> str:
    *first, end = words
    return f"{', '.join(first)} {last} {end}" if first else end


def _line(text: str) -> str:
    """A text as it stands within a line: every run of white space, line breaks among it, is one
    blank, and Hermes does nothing at it."""
    return marks.broken(_escaped(" ".join(text.split())))


def _escaped(text: str) -> str:
    """A text with every character that controls a terminal written out."""
    return "".join(sign if unicodedata.category(sign) != "Cc"
                   else sign.encode("unicode_escape").decode("ascii") for sign in text)


@answering
def _written(settings: dict, given: str | dict) -> str | dict:
    """What is given, as an answer has it."""
    return given


def _size(given: str | dict) -> int:
    """How many characters this has in an answer. It is written by the function that writes every
    answer, so that a bound holds for what the agent gets."""
    return len(_written({}, given))


def _as_many(parts: list[str], room: int, others: str) -> tuple[str, int]:
    """These parts below each other, as far as `room` characters hold them from the first on, and
    how many they are. `others` is the line that counts those for which there is no room."""
    text, told = "\n".join(parts), len(parts)
    while _size(text) > room and told:
        told -= 1
        text = "\n".join([*parts[:told], others.format(len(parts) - told)])
    return text, told


def _fitting(parts: list[str], room: int, others: str) -> str:
    return _as_many(parts, room, others)[0]
