"""The tools for the words of a job: `activity` says what stood on the recorded screens between two
moments, `search` finds when words stood there, and `spoken` when they were said in a meeting.

Where a recognizer is installed, the server reads the words on the recorded screens some minutes
after they were recorded. With each answer about them it says what it knows of the time that was
asked about: what is recorded, and how far that is read. An agent that is not told of a gap takes
the words that are missing for words that were never on a screen, so what is missing goes into the
answer as its `note` (`_note`). Where nothing is read, and the server says why, the reason stands in
the place of an answer (`_refuse_unread`). Which windows were in front is known without a recognizer
where a computer notes them, so `activity` tells them then, with the reason in its note.

A question about the last minutes has the server see to it first that these are there
(`tools.up_to_now`). The note says then up to when they are.

Both tools for the screens can be asked for one application (`application`). A server that is older
than the log of the windows answers such a question for all of them, and that answer is not passed
off as narrowed (`_about`).

The server writes one text by one distance from UTC. So a stretch in which the clock was put forward
or back is asked for in parts, and their texts stand under each other.

What was said is found in the transcripts of the meetings, and that answer has nothing of a screen.
Its `note` says how many of the meetings have no transcript, and of how many some words are still
to come (`_without`). A word that was misheard hides the place from a search for it and others, so
where no place has them all, the answer says where each of them stands by itself (`_alone`). It
does so too where one of them was said again after the newest place that has them all: a later
meeting can change what an older one said, and need not say every word of the question for that.
"""

from __future__ import annotations

import json
import math
from itertools import pairwise
from typing import Iterable

from . import tools
from .clock import Clock, signed
from .tools import No, Server, answering, clock_of, server_of

MINUTES = 24 * 60
"""How many minutes up to now `jobos_activity` is asked for at the most."""

LONGEST = 25 * 3600
"""How many seconds one text of the server covers at the most, the longest day there is. It is the
number of `jobos.server.text_api`, which this directory cannot import where Hermes has it."""

TEXT = 200
"""How many characters of a title and of a line are told of a place at the most."""

TURN = 500
"""How many characters are told of a turn. That is about what somebody says in half a minute. A
recognizer of the person's own can give a whole meeting as one turn."""

ALONE, NEWEST = 4, 2
"""Of how many words it is told where each was said by itself, and how many places of each."""

PLACE = 3 * TURN
"""How many characters the turns of a place have together at the most, with those that came next.
Nine turns of JobOS's own recognizer have about a third of it, so it holds those of another one."""

LACKS = {True: "are still to come", False: "could not be made out of the recording"}
"""What is told of words that are missing behind a turn, by whether they are still to come."""

LOOKED = 16
"""How many words of a question are looked for by themselves. Each costs the server a search, and a
question can have hundreds."""

NOTE = 1000
"""How many characters a note has at the most."""

SENTENCE = 800
"""How many characters a note has at the most of the sentence with which the server says why nothing
new is read. That can be the sentence of a recognizer's package, which nobody bounds. The longest of
JobOS's own has the command that installs a recognizer, and between 500 and 600 characters."""

TIMES = 3
"""How many times of one kind a note tells for a computer. It counts the others."""

MISHEARD = ("A word that was heard in a call can be misheard: look for the one that it sounds "
            "like.")
"""What is told where a search for words found nothing, here and in the notes of the job
(`memory.recall`). The question that is asked in a call says it as well
(`jobos.server.bot.meeting`). With one of the two a small model mostly looked once. Some of its
answers then had the person promise aloud what somebody else in the call had promised."""

SAID_ELSEWHERE = "What was said in meetings is not searched here: jobos_said finds it."
"""What is told where a search in anything else found nothing. A small model with tools over MCP
chose by their names, never looked into what was said, and answered that nothing was known."""

SEEN_ELSEWHERE = "What stood on the screens is not searched here: jobos_search finds it."
"""The same where a search in what was said, or in what was written down, found nothing. In a call a
small model asked `jobos_said` and `jobos_recall` twice each for a number that the person had typed
that morning, and had them say that it was not known."""

THE_REST = ("The `lines` of a place are only those with the words. For what else stood there give "
            "its `from` and `to` to jobos_activity.")
"""What is told beside the places that a search for words on the screens found. A large model took
the lines for the whole window, and told the person that a number was not in it. That stood two
lines below."""

NEXT_TO_THEM = ("The `lines` of a place are only those with the words, and `around` has the rows "
                "next to them. For all that stood there give its `from` and `to` to "
                "jobos_activity.")
"""The same where the places have `around`. A small model that was told `THE_REST` asked for the
rest of a list of counts, and never for that of a letter, of which it had the line `Dear Ada,`."""

UP_TO_NOW = (9, 6)
"""For how many seconds a search that found nothing waits until what was recorded up to now is read,
before it looks again and, where nothing is found then either, once more. The newest picture is read
first, which shows what a person wrote a moment ago, and the others can take as long again. Together
they are less than other questions wait: a word can be nowhere, and the person can be in a call
while the agent looks."""

KINDS = {"unread": "The words of these times{of} are not read",
         "in_part": "The words of these times{of} are read in part",
         "failed": "The words of these times{of} could not be read",
         "deleted": "These times{of} were deleted at a person's word",
         "unnoted": "Nothing is noted of the windows{of} for these times, so nothing of them is in "
                    "this answer"}
"""What a note says of the lists of times that the server gives for each computer, in this order.
`{of}` is the place of the computer's name."""


IN_FRONT = "In front: "
"""How the row of the server's text begins that says which applications were in front, and for how
long (`jobos.server.digest`)."""

LISTS = ("recorded", "deleted", "read", "in_part", "unread", "failed")
"""The lists of times that the server gives for each computer, each in the order of time. Asked
about one application it gives one more, `unnoted`: what has no log of the windows."""


@answering
def activity(settings: dict, args: dict) -> dict:
    server = server_of(settings)
    clock = clock_of(server)
    begins, ends = _up_to_now(args, clock)
    known = server.clients(ended=True)
    chosen = tools._client(server, args.get("computer"), known)
    app = _application(args)
    clients = [client["id"] for client in chosen] if chosen else None
    said = {}
    if args.get("minutes") and ends - begins <= tools.LATELY:
        said = tools.up_to_now(server, tools.FOR_THE_WORDS, clients, begins)
        # A film is not closed for a question in the last seconds of its period, and goes on behind
        # the moment of that question. Its newest picture is read first. The note names the end of
        # the film (`tools.behind`), so the answer goes as far.
        ends = max(ends, *(one.get(key) or 0 for one in said.get("computers", ())
                           for key in ("up_to", "in_part_to")), 0)
    changes = clock.turns(math.floor(begins), math.ceil(ends))
    parts = [_about(app, server.about_job(
        "activity", start=_asked(first), end=_asked(last), offset=clock.offset(first) // 60,
        client=clients, app=app))
        for first, last in pairwise([begins, *changes, ends])]
    text = parts[0]["text"]
    for change, part in zip(changes, parts[1:]):
        text += f"\n{_changed(change, clock)}\n{part['text']}"
    reading, now = _in_one([part["reading"] for part in parts]), parts[-1]["now"]
    if not any(row.lstrip().startswith(IN_FRONT) for row in text.split("\n")):
        _refuse_unread(reading)
    called = _called(server, known) if _several(known) else {}
    return {"job": server.job, "clock": clock.said, "from": tools._local(begins, clock),
            "to": tools._local(ends, clock), "now": tools._local(now, clock),
            **_narrowed_to(parts[0]), "text": text,
            "note": _note(reading, called, ends, now, clock,
                          lately=tools.behind(said, tools.FOR_THE_WORDS, called, clock),
                          coming=tools.is_on_its_way(said))}


def _application(args: dict) -> str | None:
    """The part of an application's name in the arguments, and None where there is none."""
    return tools._text(args, "application") or None


def _about(app: str | None, answer: bytes) -> dict:
    """What the server answered to a question about this application, or about all of them. One that
    knows no applications passes over the key, as over every key that is new to it, and answers for
    all: its answer does not repeat what was asked for."""
    said = json.loads(answer)
    if app and "application" not in said:
        raise No("This JobOS server is older than the plugin and cannot tell applications apart. "
                 "Without `application` it answers for all of them.")
    return said


def _narrowed_to(answer: dict) -> dict:
    """The application that an answer of the server is about, for the answer of a tool."""
    return {key: answer[key] for key in ("application",) if key in answer}


def _changed(change: int, clock: Clock) -> str:
    """The row between two texts, where the clock was put forward or back. The server writes no
    offset behind a time, and an hour can stand in both texts."""
    before, after = (signed(clock.offset(moment)) for moment in (change - 1, change))
    return (f"(the clock was changed here: the times above have the offset {before}, and those "
            f"from {tools._local(change, clock)} on have {after})")


def _in_one(readings: list[dict]) -> dict:
    """What the server says of its reading for the parts of a stretch, in their order, as it says
    it of the whole."""
    if len(readings) == 1:
        return readings[0]
    computers: dict[str, dict] = {}
    for one in (one for reading in readings for one in reading["computers"]):
        before = computers.get(one["client"], {})
        held = {name: _joined([*before.get(name, []), *one[name]])
                for name in (*LISTS, "unnoted") if name in one}
        read = [*held["read"], *held["in_part"]]
        computers[one["client"]] = {
            **one, **held, "read_from": min((begins for begins, _ in read), default=None),
            "read_to": max((ends for _, ends in read), default=None)}
    return {**readings[-1], "computers": list(computers.values())}


def _joined(stretches: list) -> list:
    """These stretches, which come in the order of time, with those as one that lie no further apart
    than the server lets two of them lie."""
    found: list = []
    for begins, ends in stretches:
        if found and begins - found[-1][1] <= tools.LATE_SECONDS:
            found[-1] = [found[-1][0], ends]
        else:
            found.append([begins, ends])
    return found


def _up_to_now(args: dict, clock: Clock) -> tuple[float, float]:
    """The stretch that `jobos_activity` is asked for, which ends now at the latest: the last
    `minutes`, or from `from` to `to`, and the last hour where none of the three is given."""
    now = int(clock.now)
    between = [name for name in ("from", "to") if args.get(name)]
    if args.get("minutes") not in (None, ""):
        if between:
            raise No("`minutes` is the time up to now, and goes with neither `from` nor `to`.")
        minutes = tools._number(args["minutes"])
        if not 1 <= minutes <= MINUTES:
            raise No(f"`minutes` is a whole number from 1 to {MINUTES}.")
        return now - 60 * minutes, now
    if not between:
        return now - 3600, now
    if "from" not in between:
        raise No("`to` goes with `from`, the moment at which the stretch begins.")
    begins, ends = _stretch(args, clock)
    ends = now if ends is None else min(ends, now)
    if begins >= now:
        # A model can take another day for today.
        reads = tools._local(now, clock)
        raise No(f"`from` is {args['from']!r}, and {clock.whose} reads {reads}: give a moment that "
                 "lies before that.", now=reads, clock=clock.said)
    if ends - begins > LONGEST:
        raise No(f"One answer covers {LONGEST // 3600} hours at the most, and from `from` to `to` "
                 "are more. Ask for a longer time in parts.")
    return begins, ends


@answering
def search(settings: dict, args: dict) -> dict:
    server = server_of(settings)
    clock, known, (begins, ends), query = _looked_for(server, args)
    app = _application(args)
    found, said = _about(app, server.about_job("search", **query, app=app)), {}
    for seconds in _waits(settings, found, query, ends, clock):
        said = tools.up_to_now(server, tools.FOR_THE_WORDS, query["client"], begins, seconds)
        if any(one["why"] in (None, "late") for one in said.get("computers", ())):
            # More can be there now. The person is told of one search.
            found = _about(app, server.about_job("search", handed_on=False, **query, app=app))
        if found["places"] or not tools.is_on_its_way(said):
            break
    _refuse_unread(found["reading"])
    called = _called(server, known)
    names = called if _several(known) else {}
    return {"job": server.job, "clock": clock.said, **_narrowed_to(found),
            "places": [_place(place, called, clock) for place in found["places"]],
            "next": found["next"],
            "note": _note(found["reading"], names, ends, clock.now, clock,
                          deleted=begins is not None or ends is not None,
                          found=bool(found["places"]),
                          lately=tools.behind(said, tools.FOR_THE_WORDS, names, clock),
                          around=any("around" in place for place in found["places"]))}


def _waits(settings: dict, found: dict, query: dict, end: float | None,
           clock: Clock) -> tuple[float, ...]:
    """For how many seconds a search waits before it looks again and once more: for none, unless
    the words that were not `found` can stand in what is being recorded. Then a computer has recorded
    something that is not here yet, which a server from before does not say, and the question goes
    up to now. One that goes on with the older places does not. Nobody waits for the answer in a
    scheduled run, and each request ends a file of the recorder."""
    comes = any(one.get("coming") and not one["skipped"]
                for one in found["reading"]["computers"])
    return UP_TO_NOW if (comes and not found["places"] and not query["next"]
                         and (end is None or end >= clock.now)
                         and not settings.get("scheduled")) else ()


@answering
def spoken(settings: dict, args: dict) -> dict:
    server = server_of(settings)
    clock, known, _, query = _looked_for(server, args)
    found = json.loads(server.about_job("said", **query))
    called = _called(server, known)
    alone = {} if query["next"] else {
        word: [_talk(place, called, clock, word) for place in places[:NEWEST]]
        for word, places in _alone(server, query, found["places"]).items()}
    return {"job": server.job, "clock": clock.said,
            "places": [_talk(place, called, clock, query["words"]) for place in found["places"]],
            **({"alone": alone} if alone else {}),
            "next": found["next"],
            "note": _without(found["missing"], clock, found=bool(found["places"] or query["next"]))}


def _alone(server: Server, query: dict, together: list[dict]) -> dict[str, list]:
    """The places of each of the words by itself, the newest first, and nothing for a single one.
    Where there are places that have them `together`, these are the ones after the end of the last
    of those.

    Of more than `ALONE` words with a place it has the ones that were said the least often: a word
    that everybody says all the time tells little of the matter and would push the others out. The
    places are counted as far as the server gives them in one answer, so a word that has more costs
    no more. One that is nowhere has an empty list, because it can have been misheard. It is left
    out where the words stand `together` at an earlier place."""
    words = list(dict.fromkeys(query["words"].split()))
    if len(words) == 1:
        return {}
    if together:
        ended = max(place["to"] for place in together)
        if query["end"] is not None and float(query["end"]) <= ended:
            return {}       # the last turn went on for longer than what was asked for
        query = query | {"start": _asked(ended)}
    # All of it lies within the stretch of the question, which the person is told of as one search.
    found = {word: json.loads(server.about_job(
        "said", handed_on=False, **query | {"words": word}))["places"] for word in words[:LOOKED]}
    rarest = sorted(filter(found.get, found), key=lambda word: len(found[word]))[:ALONE]
    return {word: places for word, places in found.items()
            if word in rarest or not (places or together)}


def _looked_for(server: Server, args: dict) -> tuple[Clock, list[dict], tuple, dict]:
    """What both searches make of their arguments: the clock, the pairings of the job, the stretch
    that was asked for, and the query for the server."""
    words = tools.looked_for(args)
    if not words:
        raise No("`words` is what to look for: a name, a number or a part of one.")
    clock = clock_of(server)
    begins, ends = _stretch(args, clock)
    known = server.clients(ended=True)
    chosen = tools._client(server, args.get("computer"), known)
    return clock, known, (begins, ends), {
        "words": words, "start": _asked(begins), "end": _asked(ends),
        "client": [client["id"] for client in chosen] if chosen else None,
        "next": str(args["next"]) if args.get("next") else None}


def _stretch(args: dict, clock: Clock) -> tuple[float | None, float | None]:
    """The moments in the arguments `from` and `to`, each None where it is left out."""
    begins, ends = (tools._moment(str(args[name]), name, clock) if args.get(name) else None
                    for name in ("from", "to"))
    if begins is not None and ends is not None and begins >= ends:
        # One of them can have an offset of its own, and the other is by the clock.
        raise No(f"`from` is {args['from']!r} and `to` is {args['to']!r}: the first has to be the "
                 "earlier one.", clock=clock.said)
    return begins, ends


def _asked(moment: float | None) -> str | None:
    """A moment as the server is asked with it, and None where none was given."""
    return None if moment is None else tools._in_seconds(moment)


def _called(server: Server, known: list[dict]) -> dict[str, str]:
    """What a computer is called in an answer, by the identifier of each of its pairings: what
    `jobos_screen` takes in `computer` for what was recorded under that pairing. It is the
    computer's name, and the pairing's own identifier where `tools._client` refuses the name or
    takes it for another computer, as where two computers share it."""
    called = {}
    for client in known:
        try:
            meant = tools._client(server, client["name"], known) or []
        except No:
            meant = []
        called[client["id"]] = client["name"] if client in meant else client["id"]
    return called


def _several(known: list[dict]) -> bool:
    """Whether these pairings are of more than one computer. The server says of each pairing which
    one stands for its computer."""
    return len({client.get("computer", client["id"]) for client in known}) > 1


def _place(place: dict, called: dict[str, str], clock: Clock) -> dict:
    """A place that a search found, as the agent is told of it. Its `computer` and its `at` lead
    `jobos_screen` to the picture in which the words were read. `own` is there where it shows
    JobOS's own page, and `around` where the server gives the rows next to the lines. An older
    server tells neither."""
    return {"computer": called.get(place["client"], place["client"]),
            "from": tools._local(place["from"], clock), "to": tools._local(place["to"], clock),
            "at": tools._exactly(place["moment"], clock), "title": _cut(place["title"], TEXT),
            "lines": [{"text": _cut(line["text"], TEXT), "box": line["box"]}
                      for line in place["lines"]],
            "more_lines": place["more_lines"],
            **({"around": [_cut(row, TEXT) for row in place["around"]]} if "around" in place
               else {}),
            **({"own": True} if place.get("own") else {})}


def _talk(place: dict, called: dict[str, str], clock: Clock, words: str) -> dict:
    """A place that a search for these words found in a meeting, as the agent is told of it. Its
    turns are lines of `jobos_transcript`, which gives the whole for its `meeting`: those that have
    a word and those that came next, in the order of time."""
    turns = sorted([*place["turns"], *place.get("then", ())], key=lambda turn: turn["start"])
    long = sum(min(len(turn["text"]), TURN) for turn in turns) > PLACE
    most = PLACE // len(turns) if long else TURN
    return {"computer": called.get(place["client"], place["client"]), "meeting": place["meeting"],
            "from": tools._local(place["from"], clock), "to": tools._local(place["to"], clock),
            "turns": [tools._line(turn | {"text": _part(turn["text"], words, most)}, clock)
                      for turn in turns],
            "more_turns": place["more_turns"],
            **({"left_out": place["left_out"]} if place.get("left_out") else {}),
            **({"then_missing": missing} if (missing := _not_there(place, clock)) else {})}


def _not_there(place: dict, clock: Clock) -> str | None:
    """What is told where more can have been said next than a place has, and None where it has
    all."""
    if "then" not in place:
        return "This server does not say what came next. jobos_transcript has it."
    if not (missing := place["then_missing"]):
        return None
    return (f"The words from {clock.written(missing['start'], '%H:%M:%S')} on "
            f"{LACKS[missing['waits']]}: this is no silence.")


def _part(text: str, words: str, most: int = TURN) -> str:
    """What is told of a turn: all of it, or `most` characters of a longer one, with `\u2026` where
    it was cut. It is the first part in which one of the words is seen, and the beginning where none
    is, as with an accent that the turn has as a character of its own."""
    # Each part begins in the middle of the one before, so a word on the edge of one is whole in
    # the next.
    begins = next((begins for begins in range(0, len(text), most // 2) if any(
        word in text[begins:begins + most].casefold() for word in words.casefold().split())), 0)
    return (("\u2026" if begins else "") + text[begins:begins + most]
            + ("\u2026" if begins + most < len(text) else ""))


def _without(missing: dict, clock: Clock, found: bool = True) -> str | None:
    """What a search in the meetings does not know, by what the server says is `missing`: a remark
    on each line, and None where there is nothing to say. Where no place was `found`, the first one
    says what else to look for."""
    meetings, remarks = missing["meetings"], []
    # None of these is told by an older server. One that does not know `open_until` searches no
    # meeting before it is over.
    going, part = missing.get("open", 0), missing.get("in_part", 0)
    until = missing.get("open_until")
    without = missing["without"] - part
    if not meetings and not going:
        remarks.append("There is no meeting in what was asked for.")
    elif not found:
        remarks.append(f"No place has all these words. {MISHEARD}")
    if not found:
        remarks.append(SEEN_ELSEWHERE)
    if without:
        remarks.append(f"{without} of {meetings} meeting{'' if meetings == 1 else 's'} "
                       f"{'has' if without == 1 else 'have'} no transcript, so what was said there "
                       "is not searched: jobos_meetings says why.")
    if part:
        remarks.append(f"Some words of {part} meeting{'' if part == 1 else 's'} are not there yet, "
                       "and are searched once they are: jobos_meetings says how far the words are "
                       "there.")
    if going and until is None:
        many, are, they = (("A meeting", "is", "it is") if going == 1 else
                           (f"{going} meetings", "are", "they are"))
        remarks.append(f"{many} may still be going on, and {are} searched once {they} over: "
                       "jobos_meetings says how far the words are there.")
    if until:
        many, are, least = (("A meeting", "is", "") if len(until) == 1 else
                            (f"{len(until)} meetings", "are", " at least"))
        remarks.append(f"{many} may still be going on, and {are} searched up to "
                       f"{clock.written(tools.minute(until[0]), '%H:%M')}{least}. Later words are "
                       "searched once they are there.")
    if until is not None and going > len(until):
        silent = going - len(until)
        many, their = ("A meeting", "its") if silent == 1 else (f"{silent} meetings", "their")
        remarks.append(f"{many} may still be going on, and none of {their} words are there yet. "
                       "They are searched once they are: jobos_meetings says what they wait for.")
    if missing["sentence"]:
        lacks = "New meetings get no transcript. Tell the person why: "
        room = NOTE - len("\n".join([lacks, *remarks]))
        remarks.insert(0, lacks + _cut(missing["sentence"], min(SENTENCE, room)))
    return "\n".join(remarks) or None


def _nothing_read(reading: dict) -> bool:
    """Whether of what was asked about no time is read, not even in part."""
    return not any(one["read"] or one["in_part"] for one in reading["computers"])


def _refuse_unread(reading: dict) -> None:
    """Refuse to answer where nothing is read and the server says why. The server has done its work,
    and the other tools do theirs, so this is no failure. The sentence can end with a command, which
    therefore stands on a line of its own."""
    if reading["sentence"] and _nothing_read(reading):
        raise No("The words on this job's recorded screens are not read. Tell the person why:\n"
                 f"{reading['sentence']}\n"
                 "jobos_timeline and jobos_screen work without the words.")


def _note(reading: dict, names: dict[str, str], end: float | None, now: float, clock: Clock,
          deleted: bool = False, found: bool | None = None, lately: Iterable[str] = (),
          coming: bool = False, around: bool = False) -> str | None:
    """What an answer cannot know, by the server's `reading` for what was asked about
    (`text_search.reading`): a remark on each line, and None where there is nothing to say.

    `names` has what each computer is called, by its identifier, and is empty where the job has one
    computer, which then needs no name. `end` is where what was asked about ends, None where it goes
    on. The times are by `clock`. With `deleted` those are told that a person had deleted. `found`
    is for a search: where it has no place, the note begins with where else to look
    (`SAID_ELSEWHERE`), and says from when to when the screens are read, and where it has some, the
    note ends with what these do not show (`THE_REST`, or `NEXT_TO_THEM` where they are told with
    what stands `around` their lines). `lately` are the remarks on the last minutes
    (`tools.behind`), where these were asked for, and `coming` is whether they say that a recording
    is on its way.

    A note has `NOTE` characters at the most. The remarks are told in their order as far as there is
    room for them, and the last sentence counts the others.
    """

    def of(one: dict) -> str:
        # A computer gives itself its name, so the name is told in quotes and on one line.
        return f" of {names[one['client']]!r}" if one["client"] in names else ""

    computers, sentence = reading["computers"], reading["sentence"]
    said = [SAID_ELSEWHERE] if found is False else []
    if sentence:
        said.append("The words of new recordings are not read. Tell the person why: "
                    + _cut(sentence, SENTENCE))
    said += [f"By the server's settings the screen{of(one)} is not read."
             for one in computers if one["skipped"]]
    said += lately
    # What a computer records now has not arrived, and an older server does not say it.
    if not coming and not any(one["recorded"] or one.get("coming") for one in computers):
        said.append(f"No screen{of(computers[0]) if len(computers) == 1 else ''} is recorded in "
                    "what was asked for.")
    for kind, begins in KINDS.items():
        if kind != "deleted" or deleted:
            said += [f"{begins.format(of=of(one))}: {_times(one[kind], clock)}."
                     for one in computers if one.get(kind)]
    if found is False:
        said += [f"The screen{of(one)} is read from {tools._local(one['read_from'], clock)} to "
                 f"{tools._local(one['read_to'], clock)}."
                 for one in computers if one["read_from"] is not None]
    # Where new recordings are not read, a person would wait for these words in vain.
    if ((end is None or now - end < tools.LATELY) and not sentence and not lately
            and not all(one["skipped"] for one in computers)):
        said.append("The words of the last minutes come once their recording has arrived and is "
                    "read.")
    if found:
        said.append(NEXT_TO_THEM if around else THE_REST)
    return _fitting(said) or None


def _times(stretches: list, clock: Clock) -> str:
    """The longest of these stretches in the order of time, and the number of the others. Of two
    that are as long the earlier one is told."""
    longest = sorted(sorted(stretches, key=lambda one: one[0] - one[1])[:TIMES])
    others = len(stretches) - len(longest)
    return (", ".join(f"{tools._local(begins, clock)} to {tools._local(ends, clock)}"
                      for begins, ends in longest)
            + (f" and {others} more" if others else ""))


def _fitting(remarks: list[str]) -> str:
    """The first of these remarks, each on a line, in `NOTE` characters together with the sentence
    that counts the others."""
    text = "\n".join(remarks)
    told = len(remarks)
    while len(text) > NOTE:
        told -= 1
        others = len(remarks) - told
        text = "\n".join([*remarks[:told],
                          f"There is no room here for {others} more "
                          f"remark{'' if others == 1 else 's'}: ask about one computer or a "
                          "shorter time."])
    return text


def _cut(text: str, most: int) -> str:
    """A text with `most` characters at the most. One that is cut ends with `\u2026`."""
    return text if len(text) <= most else text[:most - 1] + "\u2026"
