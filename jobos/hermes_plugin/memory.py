"""The tools for a job's notes: what was written down about the job and is kept by the server.

A note is a text of one kind. The person writes the brief and adds documents with the
server's commands. The agent writes the records of meetings and of days, and facts, with
`jobos_remember`, and finds and reads notes of every kind with `jobos_recall`. In a run of
a cron job it writes the records and no fact. What was prepared for a meeting the server
writes itself, from the answer of an agent.

`jobos_recall` also gives the statements of the job, which `statements` has everything about.
"""

from __future__ import annotations

import json
import time
from itertools import zip_longest
from urllib.parse import quote

from . import schemas, statements, tools, words
from .clock import Clock
from .tools import Failed, No, Server, answering, clock_of, server_of

KINDS = ("brief", "meeting", "day", "fact", "document", "preparation")
"""The kinds of note that the server keeps."""

WRITTEN = ("meeting", "day", "fact")
"""The kinds that `jobos_remember` writes. The brief is put into the system prompt of every
chat of the agent, so it is the person's text alone, and a document is a text the person
added. The tool writes neither, whatever it is asked."""

PERSONS = {
    "brief": "This tool writes no brief. The brief is put into every chat of this agent, so "
             "it is the person's text alone, and the person writes it with `jobos server "
             "brief {job} FILE`.",
    "document": "This tool writes no document. A document is a text that the person adds, "
                "with `jobos server note add {job} --kind document FILE`.",
}
"""What the tool answers when it is asked for a kind that is the person's to write."""

SCHEDULED = ("The daily pass writes the records of meetings and of days only. A fact is "
             "written in a chat with the person, and not in a scheduled run.")
"""What the tool answers when it is asked for a fact in a run of a cron job. Such a run
reads what other people said in meetings with nobody watching, and a fact is what later
chats find and trust."""

LISTED = 20
"""How many notes one answer of `jobos_recall` lists."""

ALL_LISTED = 100
"""How many notes the server lists at the most, and so how far `skip` leads."""

NARROWER = "ask with more words, a kind or fewer days."
"""How somebody comes to a shorter list."""


def _told(note: dict, clock: Clock) -> dict:
    """A note as the agent is told of it, without its text. The record of a meeting has `from` and
    `to`, when that was, unless the server is an older one. An agent that had the identifier of the
    meeting alone took the time in that for the beginning of the call."""
    told = {"id": note["id"], "kind": note["kind"], "title": note["title"],
            "changed": tools._local(note["changed"], clock), "characters": note["characters"]}
    for key in ("meeting", "day"):
        if note.get(key):
            told[key] = note[key]
    if "began" in note:
        told |= {"from": tools._from(note["began"], clock),
                 "to": tools._local(note["until"], clock)}
    return told


def _note(server: Server, identifier: str) -> dict | None:
    """One note of the job, whole. None where the job has no such note."""
    try:
        return json.loads(server.about_job(
            "notes/" + quote(identifier, safe="", errors=tools.HALVES)))["note"]
    except No as no:
        if no.more.get("code") == "no_note":
            return None
        raise


def _no_note(identifier: str) -> No:
    return No(f"This job has no note {identifier!r}. jobos_recall lists the notes and their "
              "identifiers.")


def _now_read(settings: dict, server: Server, note: dict) -> None:
    """Keep that the chat was given this note, where it is a document: a statement can quote it."""
    if note["kind"] == "document":
        tools.now_read(settings, server.job, "document", note["id"],
                       tools.Reading(note.get("wording")))


@answering
def recall(settings: dict, args: dict) -> dict:
    identifier = str(args.get("id") or "").strip()
    if identifier.startswith(statements.PREFIX):
        one = statements.whole(settings, identifier)
        if one is not None:
            return one
    if identifier:
        return _whole(settings, identifier, args)
    for name in set(args) - {*schemas.RECALL["parameters"]["properties"], "query"}:
        # The whole list would read as if these were the notes that have this text.
        if args[name] and isinstance(args[name], (str, list)):
            raise No(f"jobos_recall takes no `{name}`. It looks for `words`, and `kind` and `days` "
                     "narrow what it finds.")
    kind = str(args.get("kind") or "").strip() or None
    if kind is not None and kind not in (*KINDS, *statements.KINDS):
        raise No("`kind` is `brief`, `meeting`, `day`, `fact`, `document`, `preparation`, "
                 "`decision`, `constraint`, `commitment`, `question` or `action`.")
    since = None
    if args.get("days") not in (None, ""):
        days = tools._number(args["days"])
        if not 1 <= days <= 366:
            raise No("`days` is a whole number from 1 to 366.")
        since = int(time.time()) - days * 24 * 3600
    passed = tools.passed_over(args)
    server = server_of(settings)
    asked = {"words": tools.looked_for(args), "kind": kind, "since": since}
    # A kind that only the one of the two has asks for that one alone.
    found = (json.loads(server.about_job("notes", **asked, limit=min(passed + LISTED, ALL_LISTED)))
             if kind is None or kind in KINDS else None)
    stated = (statements.matching(server, passed=passed, **asked)
              if kind is None or kind in statements.KINDS else None)
    if found is None and stated is None:
        raise No(statements.OLDER)
    held = found["notes"] if found else []
    (accepted, unread, notes), until = _behind(
        passed, *((stated["accepted"], stated["unread"]) if stated else ([], [])),
        [held[begin:begin + LISTED] for begin in range(0, len(held), LISTED)])
    given, every = len(accepted) + len(unread) + len(notes), stated["all"] if stated else 0
    # Another statement can have been written or withdrawn between two questions.
    more = max(0, every - until[0] - until[1])
    older = bool(found) and (len(held) > until[2] or found["more"])
    goes_on = more or older and until[2] < ALL_LISTED
    answer, said, clock = {"job": server.job}, [], None
    if given:
        clock = clock_of(server)
        answer["clock"] = clock.said
    if stated:
        answer |= statements.listed(accepted, unread, clock)
        said.append(statements.how_many(len(accepted), len(unread), more, every))
    if found:
        answer["notes"], told = _listed(settings, server, notes, clock)
        if older and until[2] < ALL_LISTED:
            told += " More notes matched than these."
        said.insert(0, told or ("No more notes." if held else
                                "This job has no notes that match what was asked."))
    if not given and (held or every):
        said = [f"There is nothing more: the list has {len(held) + every}."]
    elif not given and asked["words"]:
        said += [words.MISHEARD, words.SAID_ELSEWHERE, words.SEEN_ELSEWHERE]
    elif goes_on:
        said.append(f"With `skip` {passed + given} the list goes on. For a shorter one {NARROWER}")
    if older and not goes_on:
        said.append(f"More notes matched than a list has: {NARROWER}")
    return answer | {"note": " ".join(said)}


def _behind(passed: int, *lists: list[list]) -> tuple[list[list], list[int]]:
    """What one answer has of these lists, each of which is divided into parts, behind the first
    `passed` of all; and how many of each list were given by then.

    The first answer has the first part of every list, the next one the second of each, and
    `passed` counts through them in this order. An answer goes to the end of the parts in which the
    number stands. So whichever number is asked for, going on from there gives the rest once and
    leaves nothing out, although the lists are not equally long and neither are their parts."""
    until = [0] * len(lists)
    for parts in zip_longest(*lists, fillvalue=[]):
        until = [had + len(part) for had, part in zip(until, parts)]
        given = []
        for part in parts:
            given.append(part[passed:])
            passed = max(0, passed - len(part))
        if any(given):
            return given, until
    return [[] for _ in lists], until


def _listed(settings: dict, server: Server, notes: list[dict],
            clock: Clock | None) -> tuple[list[dict], str]:
    """These notes of a list, as the agent is told of them, and the sentence on how many there are.
    Without any it is empty, and `clock` is None."""
    if not notes:
        return [], ""
    # Texts are given whole from the top of the list for as long as they fit into one
    # answer together. From the first that does not fit, a note is given by its first
    # lines, also one that would fit: what is whole is then the newest of what matched.
    listed, held, whole = [], 0, True
    for note in notes:
        told, text = _told(note, clock), None
        if whole and held + note["characters"] <= tools.PART_CHARACTERS:
            # The note is asked for by itself, a moment after the list. One that was removed
            # since, or replaced by a text that no longer fits, is listed as one that did
            # not fit.
            now = _note(server, note["id"])
            if now is not None and held + len(now["text"]) <= tools.PART_CHARACTERS:
                text = now["text"]
        whole = text is not None
        if whole:
            told["text"] = text
            held += len(text)
            _now_read(settings, server, now)
        else:
            told["excerpt"] = note["excerpt"]
        listed.append(told)
    said = f"{len(listed)} note{'' if len(listed) == 1 else 's'}, the newest change first."
    if not whole:
        said += (" Those with `excerpt` are given by their first lines and not whole: ask "
                 "with `id` for one of them whole.")
    return listed, said


def _whole(settings: dict, identifier: str, args: dict) -> dict:
    """One note in parts, as `jobos_transcript` gives a transcript."""
    part = tools._number(args.get("part") or 1)
    if part < 1:
        raise No("`part` is a whole number, 1 or more.")
    server = server_of(settings)
    note = _note(server, identifier)
    if note is None:
        raise _no_note(identifier)
    cut = tools.parts(note["text"].split("\n"), tools.PART_CHARACTERS)
    if part > len(cut):
        raise No(f"This note has {len(cut)} part{'' if len(cut) == 1 else 's'}; "
                 f"`part` is a number from 1 to {len(cut)}.", parts=len(cut))
    said = f"Part {part} of {len(cut)}."
    if part < len(cut):
        said += f" Ask for part {part + 1} for what follows."
    clock = clock_of(server)
    _now_read(settings, server, note)
    return {**_told(note, clock), "clock": clock.said, "part": part, "parts": len(cut),
            "text": "\n".join(cut[part - 1]), "note": said}


UNREAD = ("The transcript of this meeting was not read in this chat, so no record of it was "
          "written. jobos_transcript gives it.")
SO_FAR = ("You have read this meeting while more of its words were to come. Read its transcript "
          "again from part 1, and write the record from that.")
GOES_ON = ("This meeting may still be going on, so no record of it was written. Ask again a "
           "quarter of an hour after it has ended.")
TO_COME = ("The last call of this meeting has ended, and some of its words are still to come. So "
           "no record of it was written. Ask again in a few minutes.")
CHANGED = "The words of this meeting have changed since they were read. Nothing was written."
"""Why a meeting gets no record. The skill of a run that writes the record of one meeting names the
last of these, so its words stay."""


@answering
def remember(settings: dict, args: dict) -> dict:
    kind = str(args.get("kind") or "").strip()
    if kind in PERSONS:
        try:
            job = tools.job_of(settings)
        except Failed:
            job = "JOB"     # the sentence holds whatever the settings are
        raise No(PERSONS[kind].format(job=job))
    if kind not in WRITTEN:
        raise No("`kind` is `meeting`, `day` or `fact`.")
    if kind == "fact" and settings.get("scheduled"):
        raise No(SCHEDULED)
    title, text = (args.get(key) if isinstance(args.get(key), str) else ""
                   for key in ("title", "text"))
    if not title.strip() or not text.strip():
        raise No("`title` and `text` are both needed: a title of one line and the words of "
                 "the note.")
    note = {"kind": kind, "title": title.strip(), "text": text}
    if kind == "meeting":
        identifier = tools.named_meeting(args)
    elif kind == "fact" and str(args.get("id") or "").strip():
        note["id"] = str(args["id"]).strip()
    server = server_of(settings)
    if kind == "meeting":
        # The record names the words that this chat was given, and the sound that they were made
        # from. So the server refuses one of words that are others by now, and can tell a record of
        # the meeting as it is from one that was written before more was said. A record of the
        # words so far is written by the run alone that was started for it.
        read = tools.was_read(settings, server.job, "meeting", identifier)
        if read is None or read.so_far and settings.get("follows") != identifier:
            try:
                # Says why, where it can have none now.
                tools.transcribed(server, identifier, handed_on=False)
            except No as no:
                # The server says so of a meeting that goes on, of one whose last call has ended and
                # of one that is over and waits for its words. It tells them apart for one who asks
                # for the words so far.
                if no.more.get("transcript") != "waiting":
                    raise
                found = tools.transcribed(server, identifier, so_far=True, handed_on=False)
                if not found["meeting"].get("so_far"):
                    raise
                if not tools._is_told_whole(found["meeting"], found.get("missing") or []):
                    raise No(TO_COME if found["meeting"].get("hung_up") is not None
                             else GOES_ON) from None
            raise No(UNREAD if read is None else SO_FAR)
        note |= {"meeting": identifier, "input": read.input}
        if read.wording:        # which a server that knows no such key does not say
            note["wording"] = read.wording
    # Asked for before the note is written: after a failure behind that, a model writes it again.
    clock = clock_of(server)
    if kind == "day":
        note["day"] = tools._days({"day": args.get("day")}, clock)[1].isoformat()
    try:
        answer = json.loads(server.to_job("notes", note))
    except No as no:
        if no.more.get("code") == "no_note":
            raise _no_note(note.get("id", "")) from None
        if no.more.get("code") == "other_words":
            raise No(CHANGED) from None
        raise
    written = answer["note"]
    told = {"id": written["id"], "kind": written["kind"], "title": written["title"],
            "changed": tools._local(written["changed"], clock), "clock": clock.said,
            "characters": written["characters"], "replaced": answer["replaced"]}
    if kind in ("meeting", "day"):
        told[kind] = written[kind]
    return told
