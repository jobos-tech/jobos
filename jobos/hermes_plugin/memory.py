"""The tools for a job's notes: what was written down about the job and is kept by the server.

A note is a text of one kind. The person writes the brief and adds documents with the
server's commands. The agent writes the records of meetings and of days, and facts, with
`jobos_remember`, and finds and reads notes of every kind with `jobos_recall`. In a run of
a cron job it writes the records and no fact.
"""

from __future__ import annotations

import json
import time
from urllib.parse import quote

from . import tools
from .tools import Failed, Server, answering

KINDS = ("brief", "meeting", "day", "fact", "document")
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


def _told(note: dict) -> dict:
    """A note as the agent is told of it, without its text."""
    told = {"id": note["id"], "kind": note["kind"], "title": note["title"],
            "changed": tools._local(note["changed"]), "characters": note["characters"]}
    for key in ("meeting", "day"):
        if note.get(key):
            told[key] = note[key]
    return told


def _note(server: Server, identifier: str) -> dict | None:
    """One note of the job, whole. None where the job has no such note."""
    try:
        return json.loads(server.about_job("notes/" + quote(identifier, safe="")))["note"]
    except Failed as failed:
        if failed.more.get("code") == "no_note":
            return None
        raise


def _no_note(identifier: str) -> Failed:
    return Failed(f"This job has no note {identifier!r}. jobos_recall lists the notes and "
                  "their identifiers.")


@answering
def recall(settings: dict, args: dict) -> dict:
    identifier = str(args.get("id") or "").strip()
    if identifier:
        return _whole(settings, identifier, args)
    kind = str(args.get("kind") or "").strip() or None
    if kind is not None and kind not in KINDS:
        raise Failed("`kind` is `brief`, `meeting`, `day`, `fact` or `document`.")
    since = None
    if args.get("days") not in (None, ""):
        try:
            days = int(args["days"])
        except (TypeError, ValueError):
            days = 0
        if not 1 <= days <= 366:
            raise Failed("`days` is a whole number from 1 to 366.")
        since = int(time.time()) - days * 24 * 3600
    server = Server(settings)
    found = json.loads(server.about_job(
        "notes", words=str(args.get("words") or "").strip() or None, kind=kind, since=since,
        limit=LISTED))
    # Texts are given whole from the top of the list for as long as they fit into one
    # answer together. From the first that does not fit, a note is given by its first
    # lines, also one that would fit: what is whole is then the newest of what matched.
    listed, held, whole = [], 0, True
    for note in found["notes"]:
        told, text = _told(note), None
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
        else:
            told["excerpt"] = note["excerpt"]
        listed.append(told)
    if not listed:
        return {"job": server.job, "notes": [],
                "note": "This job has no notes that match what was asked."}
    said = f"{len(listed)} note{'' if len(listed) == 1 else 's'}, the newest change first."
    if not whole:
        said += (" Those with `excerpt` are given by their first lines and not whole: ask "
                 "with `id` for one of them whole.")
    if found.get("more"):
        said += (" More notes matched than these: ask with more words, a kind or fewer "
                 "days.")
    return {"job": server.job, "notes": listed, "note": said}


def _whole(settings: dict, identifier: str, args: dict) -> dict:
    """One note in parts, as `jobos_transcript` gives a transcript."""
    try:
        part = int(args.get("part") or 1)
    except (TypeError, ValueError):
        part = 0
    if part < 1:
        raise Failed("`part` is a whole number, 1 or more.")
    note = _note(Server(settings), identifier)
    if note is None:
        raise _no_note(identifier)
    cut = tools.parts(note["text"].split("\n"), tools.PART_CHARACTERS)
    if part > len(cut):
        raise Failed(f"This note has {len(cut)} part{'' if len(cut) == 1 else 's'}; "
                     f"`part` is a number from 1 to {len(cut)}.", parts=len(cut))
    said = f"Part {part} of {len(cut)}."
    if part < len(cut):
        said += f" Ask for part {part + 1} for what follows."
    return {**_told(note), "part": part, "parts": len(cut),
            "text": "\n".join(cut[part - 1]), "note": said}


@answering
def remember(settings: dict, args: dict) -> dict:
    kind = str(args.get("kind") or "").strip()
    if kind in PERSONS:
        try:
            job = tools.job_of(settings)
        except Failed:
            job = "JOB"     # the sentence holds whatever the settings are
        raise Failed(PERSONS[kind].format(job=job))
    if kind not in WRITTEN:
        raise Failed("`kind` is `meeting`, `day` or `fact`.")
    if kind == "fact" and settings.get("scheduled"):
        raise Failed(SCHEDULED)
    title, text = (args.get(key) if isinstance(args.get(key), str) else ""
                   for key in ("title", "text"))
    if not title.strip() or not text.strip():
        raise Failed("`title` and `text` are both needed: a title of one line and the words "
                     "of the note.")
    note = {"kind": kind, "title": title.strip(), "text": text}
    if kind == "meeting":
        identifier = tools.named_meeting(args)
    elif kind == "day":
        note["day"] = tools._days({"day": args.get("day")})[1].isoformat()
    elif str(args.get("id") or "").strip():
        note["id"] = str(args["id"]).strip()
    server = Server(settings)
    if kind == "meeting":
        # The record names the sound that its transcript was made from: the server can then
        # tell a record of the meeting as it is now from one that was written before its
        # sound changed. Where this process gave the transcript out, that is the sound of
        # what was read, and the meeting is not asked for again: it can be made of other
        # sound by now. Where the transcript was read elsewhere or not at all, the meeting
        # is asked for, and the sound is the one that it has now.
        sound = tools.READ.get((server.job, identifier))
        if sound is None:
            meeting = tools.transcribed(server, identifier)["meeting"]
            identifier, sound = meeting["id"], meeting["input"]
        note |= {"meeting": identifier, "input": sound}
    try:
        answer = json.loads(server.to_job("notes", note))
    except Failed as failed:
        if failed.more.get("code") == "no_note":
            raise _no_note(note.get("id", "")) from None
        raise
    written = answer["note"]
    told = {"id": written["id"], "kind": written["kind"], "title": written["title"],
            "characters": written["characters"], "replaced": answer["replaced"]}
    if kind in ("meeting", "day"):
        told[kind] = written[kind]
    return told
